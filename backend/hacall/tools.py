"""HA tools exposed to the voice LLM: read/act perimeter and spoken confirmation gate."""
import asyncio
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.services.llm_service import FunctionCallParams

from hacall import info, reminders
from hacall.confirm import Intent, parse_confirmation_intent
from hacall.ha import HAClient, HAError
from hacall.settings import Settings

log = logging.getLogger(__name__)

SECRET_DOMAINS = frozenset({"input_text", "text"})  # never told to the AI: they may hold the alarm code
HIDDEN_ATTRIBUTES = frozenset({"access_token", "entity_picture"})
REMINDER_RETRY = 60.0  # how long an interrupted set_reminder answers a retry instead of setting another
# Keys HA reads as targets: model data must never widen a call beyond its entity_id.
TARGET_KEYS = frozenset({"entity_id", "device_id", "area_id", "floor_id", "label_id", "target"})
FORBIDDEN_DOMAINS = frozenset({"shell_command", "command_line", "hassio", "python_script",
                               "script", "homeassistant", "recorder"})
# Domains or entity_ids that open the house (gate, garage, front door, intercom): in code so options cannot drop them.
ALWAYS_CRITICAL = frozenset({"lock", "alarm_control_panel", "button", "input_button",
                             "automation",  # switching one off can silence a protection
                             "switch.rele_cancello_switch_0", "switch.serranda_garage"})


@dataclass
class AllowedAction:
    service: str  # "domain.service"
    entity_id: str
    data: dict = field(default_factory=dict)
    auto_ok: bool = False

    def __post_init__(self):
        self.service = self.service.strip().lower()
        self.entity_id = self.entity_id.strip().lower()


@dataclass
class CallScope:
    """What one call may read and do; shared by CallService and the call's live ToolPolicy."""
    entities: list[str]
    allowed_actions: list[AllowedAction]
    # Notes for requests added after answer: an attempt starts with them, the live one also gets them queued.
    notes: list[str] = field(default_factory=list)
    inject: Callable[[str], Awaitable[None]] | None = None  # set by the running attempt
    outgoing: bool = False  # Dario called home (calls.start_outgoing); never inferred from the title
    reminder_devices: dict[str, str] = field(default_factory=dict)  # reminders.devices, found at answer
    visible: set[str] = field(default_factory=set)  # exposed to Assist or labelled for calls, found at answer


def check_actions(actions: list[AllowedAction]) -> None:
    for a in actions:
        if (TARGET_KEYS - {"entity_id"}) & a.data.keys():
            raise ValueError(f"allowed action {a.service} {a.entity_id} has target keys in data")


@dataclass
class ActionEvent:
    status: Literal["needs_confirmation", "executed", "failed", "rejected"]
    service: str
    entity_id: str
    message: str


@dataclass
class _Pending:
    key: str
    start_seq: int
    text: str | None = None  # first eligible turn, the only one that decides
    claimed: bool = False
    decided: asyncio.Event = field(default_factory=asyncio.Event)


class ConfirmationGate:
    """Accepts a critical action only on an affirmative user turn spoken after the request.

    Contract: call on_user_started_speaking() when the user starts a turn (Pipecat
    on_user_turn_started) and on_user_turn(text) with that turn's final transcript.
    Transcripts pair FIFO with speech starts, so a command whose transcript lands after
    the function call still counts as speech begun before request(). Only the first turn
    whose speech started after request() decides; if it is not AFFIRMATIVE the request
    is dropped and later confirms find nothing pending.

    B8 must send exactly one on_user_turn per on_user_started_speaking, call it even for
    an empty transcript so the FIFO stays aligned, and merge a turn's segments into one
    final transcript. Once any speech start has been seen, an unpaired transcript is
    ineligible (fail closed); the "starts now" fallback is only for providers that never
    emit start events.
    """

    def __init__(self, timeout: float = 3.0):
        self._timeout = timeout
        self._start_seq = 0
        self._starts: deque[int] = deque()
        self._pending: _Pending | None = None
        self._seen_start = False

    def on_user_started_speaking(self) -> None:
        self._start_seq += 1
        self._starts.append(self._start_seq)
        self._seen_start = True

    def on_user_turn(self, text: str) -> None:
        if self._starts:
            start = self._starts.popleft()
        elif self._seen_start:
            start = 0  # surplus transcript (e.g. a split command segment): never eligible
        else:  # provider without start events: the turn starts now
            self._start_seq += 1
            start = self._start_seq
        p = self._pending
        if p is None or p.text is not None or start <= p.start_seq:
            return
        p.text = text
        p.decided.set()
        if parse_confirmation_intent(text) is not Intent.AFFIRMATIVE:
            self._pending = None

    def awaits_turn(self, seq: int) -> bool:
        """Whether the turn with the seq-th speech start would decide the pending request."""
        p = self._pending
        return p is not None and p.text is None and seq > p.start_seq

    def request(self, action_key: str) -> None:
        self._pending = _Pending(action_key, self._start_seq)

    def is_pending(self, action_key: str) -> bool:
        return self._pending is not None and self._pending.key == action_key

    async def confirmed(self, action_key: str) -> bool:
        p = self._pending
        if p is None or p.key != action_key or p.claimed:
            return False
        p.claimed = True  # one decision per request, even with concurrent confirms
        try:
            async with asyncio.timeout(self._timeout):
                await p.decided.wait()
        except TimeoutError:
            return False
        finally:
            if self._pending is p:
                self._pending = None
        return parse_confirmation_intent(p.text) is Intent.AFFIRMATIVE


class ToolPolicy:
    def __init__(self, settings: Settings, scope: CallScope):
        norm = lambda xs: {x.strip().lower() for x in xs}  # noqa: E731
        self._critical = norm(settings.critical_domains) | ALWAYS_CRITICAL
        self._allowed = norm(settings.allowed_services)
        self._readable = norm(settings.readable_domains)
        check_actions(scope.allowed_actions)
        self._scope = scope  # live: requests added mid-call extend it (CallService.add_to_call)

    @property
    def reminder_devices(self) -> dict[str, str]:
        return self._scope.reminder_devices

    @property
    def visible(self) -> set[str]:
        return self._scope.visible

    def can_read(self, entity_id: str) -> bool:
        domain = entity_id.split(".", 1)[0]
        if domain in SECRET_DOMAINS:
            return False
        return (entity_id in {e.strip().lower() for e in self._scope.entities} or domain in self._readable
                or (entity_id in self._scope.visible and domain != "camera"))

    def _scope_action(self, domain: str, service: str, entity_id: str) -> AllowedAction | None:
        return next((a for a in self._scope.allowed_actions
                     if a.service == f"{domain}.{service}" and a.entity_id == entity_id), None)

    def check_call(self, domain: str, service: str, entity_id: str,
                   data: dict) -> Literal["ok", "critical", "forbidden"]:
        if domain in FORBIDDEN_DOMAINS or entity_id.split(".", 1)[0] in FORBIDDEN_DOMAINS:
            return "forbidden"
        globally = (f"{domain}.{service}" in self._allowed
                    and entity_id.split(".", 1)[0] == domain)
        if not (self._scope_action(domain, service, entity_id) or globally):
            return "forbidden"
        return "critical" if {domain, entity_id} & self._critical else "ok"

    def service_data(self, domain: str, service: str, entity_id: str, data: dict) -> dict:
        """Scope actions run their own data; global services pass the model's. entity_id is always forced."""
        action = self._scope_action(domain, service, entity_id)
        if action:
            return {**action.data, "entity_id": entity_id}
        return {**{k: v for k, v in data.items() if k not in TARGET_KEYS}, "entity_id": entity_id}


def _when_schema() -> dict:
    """When a reminder or an action happens: shared by set_reminder and schedule_action."""
    check = {
        "entity_id": {"type": "string", "description": "Se non lo conosci scrivi il nome: riceverai i candidati"},
        "state": {"type": "string", "description": "Stato di Home Assistant, es. on (porta aperta), off, home, "
                                                   "not_home (persona fuori casa)"},
        "above": {"type": "number", "description": "Per i sensori numerici: sopra questo valore"},
        "below": {"type": "number", "description": "Per i sensori numerici: sotto questo valore"},
        "for_minutes": {"type": "number", "description": "Solo se è così da tanti minuti"},
    }
    return {
        "time": {"type": "string", "description": "Orario HH:MM, 24 ore"},
        "in_minutes": {"type": "number", "description": "Tra quanti minuti, invece di time"},
        "days": {"type": "string", "description": "Con time: once (default, la prossima volta), today, tomorrow, "
                                                  "AAAA-MM-GG, daily, weekdays, weekends o giorni come mon,wed"},
        "when": {"type": "object", "description": "L'evento da aspettare, invece dell'orario",
                 "properties": check,
                 "required": ["entity_id"]},
        "only_if": {"type": "array", "description": "Condizioni che devono essere tutte vere",
                    "items": {"type": "object", "properties": check, "required": ["entity_id"]}},
        "repeat": {"type": "boolean", "description": "Con when: true per farlo ogni volta, non solo la prima"},
    }


def _reminder_schema(devices: dict[str, str]) -> FunctionSchema:
    return FunctionSchema(
        name="set_reminder",
        description=("Imposta un promemoria su un Echo, un altoparlante o un telefono, o una telefonata. Scatta a un "
                     "orario (time o in_minutes) oppure quando succede qualcosa in casa (when). Con only_if avvisa solo "
                     "se in quel momento le condizioni sono vere."),
        properties={
            "text": {"type": "string", "description": "Cosa leggere, es. Stendi i panni"},
            "device": {"type": "string", "enum": list(devices)},
            "alarm": {"type": "boolean", "description": "true per una sveglia: suona finché non la spegni. Solo sugli "
                                                        "Echo, a un orario e senza only_if"},
            **_when_schema(),
        },
        required=["text", "device"])


def register_ha_tools(llm, ha: HAClient, policy: ToolPolicy, gate: ConfirmationGate,
                      on_action: Callable[[ActionEvent], Awaitable[None]],
                      on_end: Callable[[], Awaitable[None]],
                      on_action_start: Callable[[], None] = lambda: None) -> ToolsSchema:
    async def get_state(params: FunctionCallParams):
        entity_id = params.arguments.get("entity_id")
        if isinstance(entity_id, str):
            entity_id = entity_id.strip().lower()
        if not isinstance(entity_id, str) or not policy.can_read(entity_id):
            await params.result_callback({"error": "not_allowed"})
            return
        state = ha.get_state(entity_id)
        if state is None:
            await params.result_callback({"error": "not_found"})
            return
        result = {"state": state["state"], "attributes": {k: v for k, v in state.get("attributes", {}).items()
                                                          if k not in HIDDEN_ATTRIBUTES}}
        if state.get("last_changed"):
            result["since"] = f"{datetime.fromisoformat(state['last_changed']).astimezone():%d/%m/%Y %H:%M}"
        await params.result_callback(result)

    async def call_service(params: FunctionCallParams):
        args = params.arguments
        domain, service, entity_id = args.get("domain"), args.get("service"), args.get("entity_id")
        data, confirm = args.get("data") or {}, args.get("confirm") is True
        svc = f"{domain}.{service}"

        async def reply(result: dict, status: str, message: str):
            await on_action(ActionEvent(status, svc, str(entity_id), message))
            await params.result_callback(result)

        if not all(isinstance(v, str) and v for v in (domain, service, entity_id)) or not isinstance(data, dict):
            await reply({"status": "rejected", "reason": "invalid_arguments"}, "rejected", "Richiesta non valida")
            return
        # Normalise so case tricks cannot dodge critical_domains or the forbidden list.
        domain, service, entity_id = (v.strip().lower() for v in (domain, service, entity_id))
        svc = f"{domain}.{service}"
        verdict = policy.check_call(domain, service, entity_id, data)
        if verdict == "forbidden":
            await reply({"status": "rejected", "reason": "not_allowed"}, "rejected", "Non consentito")
            return
        # A guessed id must never reach the gate or HA (checked after the perimeter so it leaks nothing).
        if ha.get_state(entity_id) is None:
            await reply({"status": "rejected", "reason": "not_found"}, "rejected", "Entità non trovata")
            return
        if verdict == "critical":
            key = f"{svc}:{entity_id}"
            if not confirm:
                gate.request(key)
                await reply({"status": "needs_confirmation", "say": "Chiedi conferma esplicita a Dario"},
                            "needs_confirmation", "Serve conferma a voce")
                return
            if not gate.is_pending(key):
                await reply({"status": "rejected", "reason": "no_pending_confirmation"},
                            "rejected", "Nessuna conferma richiesta")
                return
            if not await gate.confirmed(key):
                await reply({"status": "rejected", "reason": "not_confirmed"}, "rejected", "Non confermato")
                return
        on_action_start()  # from here HA may act, even if the call then fails or times out
        try:
            await ha.call_service(domain, service, policy.service_data(domain, service, entity_id, data))
        except HAError as e:
            log.warning("call_service %s %s failed: %s", svc, entity_id, e)
            await reply({"status": "failed", "error": str(e)}, "failed", "Non riuscito")
            return
        await reply({"status": "executed"}, "executed", "Eseguito")

    tasks: dict[str, asyncio.Task] = {}  # by tool and arguments

    async def do_set_reminder(args: dict) -> dict:
        device = str(args.get("device"))
        svc = reminders.service(device, args.get("alarm") is True)
        try:
            result = await reminders.set_reminder(ha, policy.reminder_devices, args, datetime.now(), on_action_start)
            event = ActionEvent("executed", svc, device, "Promemoria impostato")
        except reminders.ReminderError as e:
            result = {"status": "rejected", "reason": str(e)}
            event = ActionEvent("rejected", svc, device, "Promemoria non valido")
        except HAError as e:
            log.warning("set_reminder on %s failed: %s", device, e)
            result = {"status": "failed", "error": str(e)}
            event = ActionEvent("failed", svc, device, "Promemoria non riuscito")
        await on_action(event)
        return result

    async def do_schedule_action(args: dict) -> dict:
        domain, service, entity_id = (str(args.get(k) or "").strip().lower() for k in ("domain", "service", "entity_id"))
        svc, data = f"{domain}.{service}", args.get("data") or {}
        verdict = policy.check_call(domain, service, entity_id, data) if isinstance(data, dict) else "forbidden"
        try:
            if verdict == "forbidden":
                raise reminders.ReminderError("not_allowed")
            if ha.get_state(entity_id) is None:
                raise reminders.ReminderError("not_found")
            if verdict == "critical":  # when it fires nobody can give the spoken confirmation
                raise reminders.ReminderError("un'azione critica non si può programmare: serve la conferma a voce sul "
                                              "momento. Proponi un promemoria o una telefonata a quell'ora")
            result = await reminders.schedule_action(
                ha, svc, policy.service_data(domain, service, entity_id, data), args, datetime.now(), on_action_start)
            event = ActionEvent("executed", svc, entity_id, "Azione programmata")
        except reminders.ReminderError as e:
            result = {"status": "rejected", "reason": str(e)}
            event = ActionEvent("rejected", svc, entity_id, "Azione non programmata")
        except HAError as e:
            log.warning("schedule_action %s on %s failed: %s", svc, entity_id, e)
            result = {"status": "failed", "error": str(e)}
            event = ActionEvent("failed", svc, entity_id, "Azione non programmata")
        await on_action(event)
        return result

    async def guarded(work: Callable[[dict], Awaitable[dict]], args: dict) -> dict:
        try:
            return await work(args)
        except Exception as e:  # an escaped error would end the call
            log.exception("%s failed", work.__name__)
            return {"status": "failed", "error": type(e).__name__}

    async def once(params: FunctionCallParams, work: Callable[[dict], Awaitable[dict]]):
        # Own task: if Dario talks over the AI only this handler is cancelled. The work is still done
        # and logged, and the same request made again gets its result instead of a duplicate.
        key = work.__name__ + json.dumps(params.arguments, sort_keys=True, default=str)
        if key not in tasks:
            def finished(t: asyncio.Task) -> None:
                if t.cancelled() or t.result()["status"] != "executed":
                    tasks.pop(key, None)  # may be tried again

            tasks[key] = asyncio.create_task(guarded(work, dict(params.arguments)))
            tasks[key].add_done_callback(finished)
        task = tasks[key]
        try:
            await params.result_callback(await asyncio.shield(task))
        except asyncio.CancelledError:  # interrupted: a retry within a minute gets this result
            asyncio.get_running_loop().call_later(REMINDER_RETRY, tasks.pop, key, None)
            raise
        except BaseException:
            tasks.pop(key, None)
            raise
        tasks.pop(key, None)  # delivered: the same request later in the call is a new one

    async def set_reminder(params: FunctionCallParams):
        await once(params, do_set_reminder)

    async def schedule_action(params: FunctionCallParams):
        await once(params, do_schedule_action)

    async def do_list_reminders(_: dict) -> dict:
        try:
            return await reminders.list_all(ha, policy.reminder_devices)
        except HAError as e:
            return {"error": str(e)}

    async def list_reminders(params: FunctionCallParams):
        await params.result_callback(await guarded(do_list_reminders, {}))

    async def do_delete_reminder(args: dict) -> dict:
        item_id = args.get("id")
        try:
            on_action_start()
            await reminders.delete(ha, policy.reminder_devices, item_id)
            result, event = {"status": "executed"}, ("executed", "Eliminato")
        except (reminders.ReminderError, KeyError) as e:
            result, event = {"status": "rejected", "reason": str(e)}, ("rejected", "Non trovato")
        except HAError as e:
            result, event = {"status": "failed", "error": str(e)}, ("failed", "Non eliminato")
        await on_action(ActionEvent(event[0], "delete_reminder", str(item_id), event[1]))
        return result

    async def delete_reminder(params: FunctionCallParams):
        await once(params, do_delete_reminder)

    async def do_read_info(args: dict) -> dict:
        try:
            return await info.read(ha, policy.visible, policy.can_read, args, datetime.now())
        except (info.InfoError, HAError) as e:
            log.info("read_info %s: %s", args.get("kind"), e)
            return {"error": str(e)}

    async def read_info(params: FunctionCallParams):
        await params.result_callback(await guarded(do_read_info, params.arguments))

    async def end_call(params: FunctionCallParams):
        await params.result_callback({"status": "ending"})
        await on_end()

    llm.register_function("get_state", get_state)
    llm.register_function("call_service", call_service)
    llm.register_function("end_call", end_call)
    llm.register_function("schedule_action", schedule_action)
    llm.register_function("list_reminders", list_reminders)
    llm.register_function("delete_reminder", delete_reminder)
    llm.register_function("read_info", read_info)
    if policy.reminder_devices:
        llm.register_function("set_reminder", set_reminder)
    return ToolsSchema(standard_tools=[
        *([_reminder_schema(policy.reminder_devices)] if policy.reminder_devices else []),
        FunctionSchema(
            name="schedule_action",
            description=("Programma un servizio di Home Assistant per dopo: a un orario, tra tot minuti (time o "
                         "in_minutes) o quando succede qualcosa in casa (when). Per farlo subito usa call_service. "
                         "Le azioni critiche non si possono programmare."),
            properties={
                "domain": {"type": "string", "description": "Es. light"},
                "service": {"type": "string", "description": "Es. turn_off"},
                "entity_id": {"type": "string"},
                "data": {"type": "object", "description": "Dati aggiuntivi del servizio"},
                **_when_schema(),
            },
            required=["domain", "service", "entity_id"]),
        FunctionSchema(
            name="list_reminders",
            description="Elenca promemoria e sveglie degli Echo, e i promemoria e le azioni programmati a voce.",
            properties={},
            required=[]),
        FunctionSchema(
            name="delete_reminder",
            description="Elimina un promemoria, una sveglia o un'azione programmata, con l'id dato da list_reminders.",
            properties={"id": {"type": "string"}},
            required=["id"]),
        FunctionSchema(
            name="read_info",
            description=("Legge informazioni di casa: weather (previsioni dei prossimi giorni), weather_hours (prossime "
                         "24 ore), calendar (impegni), todo (liste, es. la spesa), history (cambi di stato passati di "
                         "un'entità), camera (descrive cosa vede ora una telecamera: ci vuole qualche secondo, "
                         "avvisa Dario prima di usarlo)."),
            properties={
                "kind": {"type": "string", "enum": list(info.KINDS)},
                "entity_id": {"type": "string", "description": "Obbligatorio per history; per gli altri solo se ne "
                                                               "serve uno preciso"},
                "date": {"type": "string", "description": "calendar e history: primo giorno, AAAA-MM-GG (default oggi)"},
                "days": {"type": "number", "description": "calendar (max 31) e history (max 7): quanti giorni, "
                                                          "default 1"},
                "question": {"type": "string", "description": "camera: cosa vuole sapere Dario"},
            },
            required=["kind"]),
        FunctionSchema(
            name="get_state",
            description="Legge lo stato attuale di un'entità di Home Assistant e da quando è così (since).",
            properties={"entity_id": {"type": "string", "description": "Es. light.cucina"}},
            required=["entity_id"]),
        FunctionSchema(
            name="call_service",
            description=("Esegue un servizio di Home Assistant su un'entità. Per azioni critiche la prima "
                         "chiamata restituisce needs_confirmation: chiedi conferma a voce, poi richiama "
                         "con confirm=true solo dopo la risposta dell'utente."),
            properties={
                "domain": {"type": "string", "description": "Es. light"},
                "service": {"type": "string", "description": "Es. turn_on"},
                "entity_id": {"type": "string"},
                "data": {"type": "object", "description": "Dati aggiuntivi del servizio"},
                "confirm": {"type": "boolean", "description": "true solo dopo conferma vocale"},
            },
            required=["domain", "service", "entity_id"]),
        FunctionSchema(
            name="end_call",
            description="Chiude la chiamata. Usalo solo dopo che Dario ha salutato o ha detto che non gli "
                        "serve altro, e dopo aver salutato. Mai subito dopo un'azione.",
            properties={},
            required=[]),
    ])
