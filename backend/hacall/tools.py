"""HA tools exposed to the voice LLM: read/act perimeter and spoken confirmation gate."""
import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.services.llm_service import FunctionCallParams

from hacall.confirm import Intent, parse_confirmation_intent
from hacall.ha import HAClient, HAError
from hacall.settings import Settings

log = logging.getLogger(__name__)

FORBIDDEN_DOMAINS = frozenset({"shell_command", "command_line", "hassio", "python_script",
                               "script", "homeassistant", "recorder"})


@dataclass
class AllowedAction:
    service: str  # "domain.service"
    entity_id: str
    data: dict = field(default_factory=dict)


@dataclass
class CallScope:
    entities: list[str]
    allowed_actions: list[AllowedAction]


@dataclass
class ActionEvent:
    status: Literal["needs_confirmation", "executed", "failed", "rejected"]
    service: str
    entity_id: str
    message: str


class ConfirmationGate:
    """Accepts a critical action only on an affirmative user turn spoken after the request."""

    def __init__(self, timeout: float = 3.0):
        self._timeout = timeout
        self._turns = 0
        self._last_text = ""
        self._pending: tuple[str, int] | None = None
        self._event = asyncio.Event()

    def on_user_turn(self, text: str) -> None:
        self._turns += 1
        self._last_text = text
        self._event.set()
        self._event = asyncio.Event()

    def request(self, action_key: str) -> None:
        self._pending = (action_key, self._turns)

    def is_pending(self, action_key: str) -> bool:
        return self._pending is not None and self._pending[0] == action_key

    async def confirmed(self, action_key: str) -> bool:
        if not self.is_pending(action_key):
            return False
        index = self._pending[1]
        self._pending = None  # one decision per request, whatever the outcome
        try:
            async with asyncio.timeout(self._timeout):
                while self._turns <= index:
                    await self._event.wait()
        except TimeoutError:
            return False
        # Latest turn = the user's current answer; anything but a clear yes refuses.
        return parse_confirmation_intent(self._last_text) is Intent.AFFIRMATIVE


class ToolPolicy:
    def __init__(self, settings: Settings, scope: CallScope):
        self._settings, self._scope = settings, scope

    def can_read(self, entity_id: str) -> bool:
        return (entity_id in self._scope.entities
                or entity_id.split(".", 1)[0] in self._settings.readable_domains)

    def _scope_action(self, domain: str, service: str, entity_id: str) -> AllowedAction | None:
        return next((a for a in self._scope.allowed_actions
                     if a.service == f"{domain}.{service}" and a.entity_id == entity_id), None)

    def check_call(self, domain: str, service: str, entity_id: str,
                   data: dict) -> Literal["ok", "critical", "forbidden"]:
        if domain in FORBIDDEN_DOMAINS or entity_id.split(".", 1)[0] in FORBIDDEN_DOMAINS:
            return "forbidden"
        globally = (f"{domain}.{service}" in self._settings.allowed_services
                    and entity_id.split(".", 1)[0] == domain)
        if not (self._scope_action(domain, service, entity_id) or globally):
            return "forbidden"
        return "critical" if domain in self._settings.critical_domains else "ok"

    def service_data(self, domain: str, service: str, entity_id: str, data: dict) -> dict:
        """Scope actions run their own data; global services pass the model's. entity_id is always forced."""
        action = self._scope_action(domain, service, entity_id)
        return {**(action.data if action else data), "entity_id": entity_id}


def register_ha_tools(llm, ha: HAClient, policy: ToolPolicy, gate: ConfirmationGate,
                      on_action: Callable[[ActionEvent], Awaitable[None]],
                      on_end: Callable[[], Awaitable[None]]) -> ToolsSchema:
    async def get_state(params: FunctionCallParams):
        entity_id = params.arguments.get("entity_id")
        if not isinstance(entity_id, str) or not policy.can_read(entity_id):
            await params.result_callback({"error": "not_allowed"})
            return
        state = ha.get_state(entity_id)
        if state is None:
            await params.result_callback({"error": "not_found"})
            return
        await params.result_callback({"state": state["state"], "attributes": state.get("attributes", {})})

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
        verdict = policy.check_call(domain, service, entity_id, data)
        if verdict == "forbidden":
            await reply({"status": "rejected", "reason": "not_allowed"}, "rejected", "Non consentito")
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
        try:
            await ha.call_service(domain, service, policy.service_data(domain, service, entity_id, data))
        except HAError as e:
            log.warning("call_service %s %s failed: %s", svc, entity_id, e)
            await reply({"status": "failed", "error": str(e)}, "failed", "Non riuscito")
            return
        await reply({"status": "executed"}, "executed", "Eseguito")

    async def end_call(params: FunctionCallParams):
        await params.result_callback({"status": "ending"})
        await on_end()

    llm.register_function("get_state", get_state)
    llm.register_function("call_service", call_service)
    llm.register_function("end_call", end_call)
    return ToolsSchema(standard_tools=[
        FunctionSchema(
            name="get_state",
            description="Legge lo stato attuale di un'entità di Home Assistant.",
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
            description="Chiude la chiamata dopo aver salutato.",
            properties={},
            required=[]),
    ])
