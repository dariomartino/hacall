"""Reminders on any device that can give one: at a time, or when something happens in the house.

Devices: the Echos with TECHO5 firmware, speakers (Google Home, soundbar, TV: read aloud through
script.notifica), phones, watches and tablets (notification), or a call from the house. A plain time on an Echo is kept by the
Echo itself. Everything else becomes an HA automation that gives the reminder when it fires. One-shot automations switch themselves off,
and the Cleaner deletes them. The same automations also run a delayed or conditional action.
"""
import asyncio
import logging
import re
from collections.abc import Callable
from datetime import date, datetime, time, timedelta

from hacall import automations
from hacall.ha import HAClient, HAError

log = logging.getLogger(__name__)

SUFFIX = "_reminder_set"  # esphome.<node>_reminder_set(time, days, label, ring_on)
ALARM = "_alarm_set"  # esphome.<node>_alarm_set(time, days, label): rings until stopped
SPEAK_SCRIPT = "notifica"  # Dario's one script for house announcements; it also notifies the phone
SPEAKER_FEATURES = 512 | 4  # media_player PLAY_MEDIA and VOLUME_SET
LIST_TIMEOUT = 3.0  # the registries must not hold up the start of a call
MAX_TEXT = 200
MAX_CANDIDATES = 15
MIN_LEAD = timedelta(seconds=20)  # creating the automation takes a few seconds: the time must not pass meanwhile
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # date.weekday() order
DAY_SETS = {"daily": WEEKDAYS, "weekdays": WEEKDAYS[:5], "weekends": WEEKDAYS[5:]}
ON_OFF = frozenset({"binary_sensor", "switch", "light", "input_boolean"})
ALIAS = "⏰ Promemoria · "
ACTION_ALIAS = "⏳ Azione · "
OWN = (ALIAS, ACTION_ALIAS)
CALL = "telefonata"  # reminder device: the house calls Dario
CALL_EVENT = "ha_voice_call_request"
# Last action of a one-shot reminder, and how the Cleaner recognises it.
SELF_OFF = {"action": "automation.turn_off", "target": {"entity_id": "{{ this.entity_id }}"},
            "data": {"stop_actions": False}}
HIDDEN = ("input_text.", "text.")  # may hold secrets (the alarm code): never offered as candidates


class ReminderError(Exception):
    """Refused; the message is Italian and tells the AI what to fix."""


def is_echo(device: str) -> bool:
    return "." not in device and device != CALL  # an ESPHome node; the others are media_player.x or notify.x


async def devices(ha: HAClient) -> dict[str, str]:
    """What can give a reminder, with a description for the AI: Echos, speakers, phones."""
    services = await ha.command({"type": "get_services"}) or {}
    echos = sorted(s.removesuffix(SUFFIX) for s in services.get("esphome", {}) if s.endswith(SUFFIX))
    found = {e: e.replace("_", " ").title() for e in echos}
    if "altoparlanti" in ((services.get("script", {}).get(SPEAK_SCRIPT) or {}).get("fields") or {}):
        try:
            async with asyncio.timeout(LIST_TIMEOUT):
                found |= await _speakers(ha)
        except (HAError, TimeoutError) as e:
            log.warning("cannot list the speakers for reminders: %r", e)
    for s in sorted(services.get("notify", {})):
        if s.startswith("mobile_app_"):
            found[f"notify.{s}"] = "notifica su " + s.removeprefix("mobile_app_").replace("_", " ")
    return found | {CALL: "la casa telefona a Dario"}


async def _speakers(ha: HAClient) -> dict[str, str]:
    entities, registry, areas = await asyncio.gather(*(
        ha.command({"type": f"config/{r}_registry/list"}) for r in ("entity", "device", "area")))
    by_id = {d["id"]: d for d in registry}
    area_names = {a["area_id"]: a["name"] for a in areas}
    same: dict[str, list[tuple[str, str, dict]]] = {}
    # Music Assistant repeats the Cast speakers under the same unique_id, sometimes with a better name.
    for e in sorted(entities, key=lambda e: (e.get("platform") == "music_assistant", e["entity_id"])):
        st = ha.get_state(e["entity_id"])
        # alexa_media cannot play a TTS file
        if not e["entity_id"].startswith("media_player.") or not st or e.get("platform") == "alexa_media":
            continue
        device, attrs = by_id.get(e.get("device_id")) or {}, st.get("attributes") or {}
        features = int(attrs.get("supported_features") or 0)
        if (st["state"] == "unavailable" or features & SPEAKER_FEATURES != SPEAKER_FEATURES
                or device.get("manufacturer") == "TECHO5"):  # the Echos are offered as such
            continue
        area = area_names.get(e.get("area_id") or device.get("area_id"))
        same.setdefault(e.get("unique_id") or e["entity_id"], []).append(
            (e["entity_id"], (attrs.get("friendly_name") or e["entity_id"]).strip(),
             {"model": device.get("model"), "area": area}))
    out = {}
    for group in same.values():
        names = " / ".join(dict.fromkeys(name for _, name, _ in group))
        details = [next((i[k] for _, _, i in group if i[k]), None) for k in ("model", "area")]
        out[group[0][0]] = f"{names} ({', '.join(d for d in details if d) or 'altoparlante'})"
    return out


def service(device: str, alarm: bool = False) -> str:
    """The HA action that gives the reminder there."""
    if is_echo(device):
        return f"esphome.{device}{ALARM if alarm else SUFFIX}"
    if device == CALL:
        return CALL_EVENT
    return f"script.{SPEAK_SCRIPT}" if device.startswith("media_player.") else device


def _give(device: str, text: str) -> list[dict]:
    """Automation actions that give the reminder now."""
    if is_echo(device):
        # Without asking for the response HA does not report a refusal; the error keeps the automation alive.
        return [{"action": service(device), "response_variable": "echo",
                 "data": {"time": "in 1 minute", "days": "once", "label": text, "ring_on": ""}},
                {"if": [{"condition": "template", "value_template": "{{ not (echo.id | default(false)) }}"}],
                 "then": [{"stop": "l'Echo non ha confermato il promemoria", "error": True}]}]
    if device == CALL:  # urgent: Dario asked for this call, so it neither waits nor stops at quiet hours
        return [{"event": CALL_EVENT, "event_data": {
            "title": text[:120], "context": f"Dario aveva chiesto di essere chiamato per questo: {text}",
            "level": "urgente", "dedupe_key": f"promemoria {text}"}}]
    if device.startswith("media_player."):
        return [{"action": service(device), "data": {"titolo": "⏰ Promemoria", "messaggio": f"Promemoria: {text}",
                                                     # the other levels drop the notification if the phone is offline
                                                     "livello": "info", "voce": True,
                                                     "altoparlanti": [device]}}]
    return [{"action": service(device), "data": {"title": "⏰ Promemoria", "message": text, "data": {  # no ttl 0: an offline phone gets it later
        "priority": "high", "channel": "Promemoria"}}}]


def _clock(value) -> time:
    if not isinstance(value, str) or not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", value.strip()):
        raise ReminderError("time deve essere HH:MM (24 ore)")
    h, m = value.strip().split(":")
    return time(int(h), int(m))


def _schedule(args: dict, now: datetime) -> tuple[time, date | list[str]] | None:
    """(time, the one date or the weekdays); None without a time."""
    minutes, at, days = args.get("in_minutes"), args.get("time"), str(args.get("days") or "once").strip().lower()
    if minutes:
        if isinstance(minutes, bool) or not isinstance(minutes, int | float) or not 0 < minutes <= 525600:
            raise ReminderError("in_minutes deve essere un numero positivo")
        when = now + timedelta(minutes=minutes, seconds=59)  # rounded up: never early
        return time(when.hour, when.minute), when.date()
    if not at:
        return None
    clock, today = _clock(at), now.date()
    if days in DAY_SETS:
        return clock, list(DAY_SETS[days])
    passed = datetime.combine(today, clock) <= now
    if days == "once":
        return clock, today + timedelta(days=passed)
    if days in ("today", "tomorrow"):
        day = today + timedelta(days=days == "tomorrow")
    else:
        names = [d for d in re.split(r"[,\s]+", days) if d]
        if names and all(d in WEEKDAYS for d in names):
            return clock, names
        try:
            day = date.fromisoformat(days)
        except ValueError:
            raise ReminderError("days non valido: once, today, tomorrow, AAAA-MM-GG, daily, weekdays, weekends "
                                "o giorni come mon,wed") from None
    if day < today or (day == today and passed):
        raise ReminderError("quel momento è già passato")
    return clock, day


def _candidates(ha: HAClient, text: str) -> list[str]:
    words = [w for w in re.split(r"[\W_]+", text.lower()) if len(w) > 2]
    found = []
    for s in ha.all_states():
        eid, name = s["entity_id"], (s.get("attributes") or {}).get("friendly_name") or ""
        hits = sum(w in f"{eid} {name}".lower() for w in words)
        if hits and not eid.startswith(HIDDEN):
            found.append((-hits, eid, name))
    return [f"{eid} — {name}" for _, eid, name in sorted(found)[:MAX_CANDIDATES]]


def _check(ha: HAClient, c, field: str) -> tuple[dict, bool]:
    """HA keys shared by triggers and conditions for one model condition, and whether it is numeric."""
    if not isinstance(c, dict) or not isinstance(c.get("entity_id"), str):
        raise ReminderError(f"{field}: serve entity_id")
    eid = c["entity_id"].strip().lower()
    st = None if eid.startswith(HIDDEN) else ha.get_state(eid)
    if st is None:
        found = _candidates(ha, eid)
        raise ReminderError(f"{field}: entità {eid} inesistente. "
                            + ("Forse una di queste: " + "; ".join(found) if found else "Nessun nome simile"))
    limits = {k: c[k] for k in ("above", "below") if c.get(k) is not None}
    if limits:
        if not all(isinstance(v, int | float) and not isinstance(v, bool) for v in limits.values()):
            raise ReminderError(f"{field}: above e below devono essere numeri")
        return {"entity_id": eid, **limits}, True
    state = c.get("state")
    if not isinstance(state, str) or not state.strip():
        raise ReminderError(f"{field}: serve state, above o below")
    state, attrs = state.strip(), st.get("attributes") or {}
    valid = ["on", "off"] if eid.split(".", 1)[0] in ON_OFF else attrs.get("options") or attrs.get("hvac_modes")
    if valid and state not in valid:  # HA would accept it and the reminder would never fire
        raise ReminderError(f"{field}: {eid} può valere solo {', '.join(map(str, valid))}")
    return {"entity_id": eid, "state": state}, False


def _for(c: dict, field: str) -> dict:
    minutes = c.get("for_minutes")
    if not minutes:
        return {}
    if isinstance(minutes, bool) or not isinstance(minutes, int | float) or not 0 < minutes <= 525600:
        raise ReminderError(f"{field}: for_minutes deve essere un numero positivo")
    return {"for": {"seconds": round(minutes * 60)}}


def _condition(ha: HAClient, c, field: str) -> dict:
    keys, numeric = _check(ha, c, field)
    lasting = _for(c, field)
    if numeric and lasting:  # HA numeric_state conditions have no "for"
        raise ReminderError(f"{field}: for_minutes non vale con above o below")
    return {"condition": "numeric_state" if numeric else "state", **keys, **lasting}


def _already_true(ha: HAClient, trigger: dict) -> bool:
    """A trigger waits for a change: one that holds now fires only the next time."""
    state = (ha.get_state(trigger["entity_id"]) or {}).get("state")
    if "to" in trigger:
        return state == trigger["to"]
    try:
        value = float(state)
    except (TypeError, ValueError):
        return False
    return trigger.get("above", float("-inf")) < value < trigger.get("below", float("inf"))


def _trigger(ha: HAClient, when) -> dict:
    keys, numeric = _check(ha, when, "when")
    if numeric:
        t = {"trigger": "numeric_state", **keys}
    else:
        # not_from: a restart or a dropout coming back is not the event Dario is waiting for
        t = {"trigger": "state", "entity_id": keys["entity_id"], "to": keys["state"],
             "not_from": ["unavailable", "unknown"]}
    return t | _for(when, "when")


def _when_text(args: dict, schedule: tuple[time, date | list[str]] | None) -> str:
    def one(c: dict) -> str:
        signs = {"state": "=", "above": ">", "below": "<"}
        return " ".join([c["entity_id"], *(f"{sign} {c[k]}" for k, sign in signs.items() if c.get(k) is not None)])

    if schedule:
        clock, day = schedule
        out = f"alle {clock:%H:%M} " + (f"del {day:%d/%m/%Y}" if isinstance(day, date) else f"({','.join(day)})")
    else:
        out = one(args["when"])
    return out + "".join(f", se {one(c)}" for c in args.get("only_if") or [])


def _automation(ha: HAClient, actions: list[dict], alias: str, what: str, args: dict,
                schedule: tuple[time, date | list[str]] | None) -> dict:
    only_if = args.get("only_if") or []
    if not isinstance(only_if, list):
        raise ReminderError("only_if deve essere una lista")
    conditions = [_condition(ha, c, "only_if") for c in only_if]
    once = args.get("repeat") is not True
    if schedule:
        clock, day = schedule
        trigger = {"trigger": "time", "at": f"{clock:%H:%M}:00"}
        once = isinstance(day, date)
        if once:  # only_if moves into the actions: when it is false that day, the automation is over all the same
            if conditions:
                actions = [{"if": conditions, "then": actions}]
            conditions = [{"condition": "template",
                           "value_template": "{{ now().date().isoformat() == '%s' }}" % day.isoformat()}]
        else:
            conditions.insert(0, {"condition": "time", "weekday": day})
    else:
        trigger = _trigger(ha, args["when"])
    actions = list(actions)
    if once:  # last, so a reminder the Echo missed (offline, refused) stays armed
        actions.append(SELF_OFF)
    return {"alias": alias,
            "description": f"Creato a voce in chiamata: {what}. Quando: {_when_text(args, schedule)}."
                           + (" Si elimina da solo dopo la prima volta." if once else ""),
            "triggers": [trigger], "conditions": conditions, "actions": actions, "mode": "single"}


def _when(args: dict, now: datetime) -> tuple[time, date | list[str]] | None:
    """The schedule, or None for an event; exactly one of the two."""
    schedule = _schedule(args, now)
    if bool(schedule) == bool(args.get("when")):
        raise ReminderError("indica o un orario (time o in_minutes) o un evento (when), non entrambi: "
                            "per un orario con condizioni usa only_if")
    return schedule


def _rings(alarm: dict, clock: time, day: date | list[str], text: str) -> bool:
    """Whether this entry of the Echo's list is the alarm just asked for, not an older one on other days."""
    if (not alarm.get("on") or alarm.get("reminder") or alarm.get("label") != text
            or alarm.get("time") != f"{clock:%H:%M}" or not alarm.get("next")):
        return False
    rings = date.fromisoformat(alarm["next"][:10])
    if isinstance(day, date):
        return alarm.get("date") == day.isoformat() == rings.isoformat()
    return not alarm.get("date") and WEEKDAYS[rings.weekday()] in day


async def set_reminder(ha: HAClient, known: dict[str, str], args: dict, now: datetime,
                       on_start: Callable[[], None] = lambda: None) -> dict:
    """Set the reminder the AI asked for; raises ReminderError (nothing set) or HAError.

    on_start runs once the request is valid, right before HA may act.
    """
    # The text goes into an HA action, where braces would run as a template.
    text = re.sub(r"[{}]", "", args["text"]).strip()[:MAX_TEXT] if isinstance(args.get("text"), str) else ""
    if not text:
        raise ReminderError("manca il testo del promemoria")
    device = args.get("device")
    if not isinstance(device, str) or device not in known:
        raise ReminderError("device deve essere uno tra: " + ", ".join(known))
    schedule = _when(args, now)
    alarm = args.get("alarm") is True
    if alarm and (not is_echo(device) or not schedule or args.get("only_if")):
        raise ReminderError("una sveglia che suona finché non la spegni si può mettere solo su un Echo, a un orario e "
                            "senza condizioni. Proponi a Dario un Echo, oppure un promemoria (senza alarm)")
    if schedule and is_echo(device) and not args.get("only_if"):
        clock, day = schedule
        days = day.isoformat() if isinstance(day, date) else ",".join(day)
        on_start()
        if alarm:
            await ha.call_service("esphome", device + ALARM, {"time": f"{clock:%H:%M}", "days": days, "label": text})
            # This action answers nothing, not even a refusal: only the Echo's own list tells.
            if not any(_rings(a, clock, day, text) for a in await _echo_list(ha, device)):
                raise HAError("l'Echo non ha confermato la sveglia")
            return {"status": "executed", "time": f"{clock:%H:%M}", "days": days}
        # return_response: without it HA does not report a reminder the Echo refused
        result = await ha.command({"type": "call_service", "domain": "esphome", "service": device + SUFFIX,
                                   "service_data": {"time": f"{clock:%H:%M}", "days": days, "label": text,
                                                    "ring_on": ""}, "return_response": True})
        if not ((result or {}).get("response") or {}).get("id"):
            raise HAError("l'Echo non ha confermato il promemoria")
        return {"status": "executed", "time": f"{clock:%H:%M}", "days": days}
    out = await _create(ha, _give(device, text), f"{ALIAS}{text[:60]}", f'"{text}" su {device}', args, schedule, now,
                        on_start)
    if is_echo(device):
        out["note"] = "quando scatta, l'Echo suona entro 1-2 minuti"
    elif device == CALL:
        out["note"] = "quando scatta la casa chiama subito, anche di notte"
    elif device.startswith("media_player."):
        out["note"] = "lo legge una volta sola ad alta voce, e arriva anche una notifica sul telefono"
    return out


async def _create(ha: HAClient, actions: list[dict], alias: str, what: str, args: dict,
                  schedule: tuple[time, date | list[str]] | None, now: datetime,
                  on_start: Callable[[], None]) -> dict:
    if schedule and isinstance(schedule[1], date):
        if datetime.combine(schedule[1], schedule[0]) - now < MIN_LEAD:
            raise ReminderError("mancano pochi secondi a quell'orario: usa in_minutes")
    config = _automation(ha, actions, alias, what, args, schedule)
    only_if = config["actions"][0].get("if", [])
    if err := await automations.validate(ha, config["triggers"], config["conditions"] + only_if):
        raise ReminderError(f"Home Assistant rifiuta la condizione: {err}")
    on_start()
    await automations.create_automation(ha, config)
    out = {"status": "executed"}
    if schedule:
        out |= {"time": f"{schedule[0]:%H:%M}",
                "days": schedule[1].isoformat() if isinstance(schedule[1], date) else ",".join(schedule[1])}
    elif _already_true(ha, config["triggers"][0]):
        out["warning"] = "la condizione è già vera adesso: scatterà solo la prossima volta. Dillo a Dario"
    return out


def _has_braces(v) -> bool:
    if isinstance(v, dict):
        return any(_has_braces(x) for kv in v.items() for x in kv)
    if isinstance(v, list):
        return any(map(_has_braces, v))
    return isinstance(v, str) and ("{" in v or "}" in v)


async def schedule_action(ha: HAClient, svc: str, data: dict, args: dict, now: datetime,
                          on_start: Callable[[], None] = lambda: None) -> dict:
    """Run svc later or on an event. The caller has already checked that Dario may run it without confirmation."""
    if _has_braces(data):  # in an automation they would run as a template
        raise ReminderError("data non può contenere parentesi graffe")
    schedule = _when(args, now)
    entity_id = data["entity_id"]
    name = ((ha.get_state(entity_id) or {}).get("attributes") or {}).get("friendly_name") or entity_id
    what = f"{svc} su {name}"
    # an action that fails must not stay armed for the next event
    return await _create(ha, [{"action": svc, "data": data, "continue_on_error": True}], f"{ACTION_ALIAS}{what}"[:80], what, args, schedule, now,
                         on_start)


async def _echo_list(ha: HAClient, echo: str) -> list[dict]:
    listed = await ha.command({"type": "call_service", "domain": "esphome", "service": echo + "_alarms_list",
                               "service_data": {}, "return_response": True})
    return ((listed or {}).get("response") or {}).get("alarms") or []


async def list_all(ha: HAClient, known: dict[str, str]) -> dict:
    """Reminders and alarms on the Echos, whoever set them, and the automations made by voice."""
    items, unreachable = [], []
    for echo in filter(is_echo, known):
        try:
            items += [{"id": f"{echo}:{a['id']}", "kind": "promemoria" if a.get("reminder") else "sveglia",
                       "device": echo, "text": a.get("label"), "time": a.get("time"),
                       "days": a.get("date") or a.get("days"), "on": a.get("on")} for a in await _echo_list(ha, echo)]
        except HAError as e:
            log.warning("cannot list the reminders of %s: %s", echo, e)
            unreachable.append(echo)
    items += [{"id": r.id, "kind": "azione" if r.alias.startswith(ACTION_ALIAS) else "promemoria",
               "text": r.description or r.alias, "on": r.enabled}
              for r in await automations.list_rules(ha) if r.alias.startswith(OWN)]
    return {"items": items} | ({"unreachable": unreachable} if unreachable else {})


async def delete(ha: HAClient, known: dict[str, str], item_id) -> None:
    """Delete one item of list_all, and nothing else."""
    items = (await list_all(ha, known))["items"]
    if item_id not in [i["id"] for i in items]:
        raise ReminderError("id inesistente: usa un id di list_reminders")
    echo, _, alarm_id = item_id.rpartition(":")
    if not echo:
        await automations.delete_rule(ha, item_id)
        return
    await ha.call_service("esphome", echo + "_alarm_delete_id", {"id": alarm_id})
    if any(str(a["id"]) == alarm_id for a in await _echo_list(ha, echo)):  # the action does not report a refusal
        raise HAError("l'Echo non l'ha eliminato")


def _done(ha: HAClient, entity_id: str) -> bool:
    """Off after having run: one switched off by hand before it ever fired is kept."""
    st = ha.get_state(entity_id) or {}
    return st.get("state") == "off" and bool((st.get("attributes") or {}).get("last_triggered"))


async def delete_done(ha: HAClient) -> None:
    """Delete the one-shot automations made by voice that already did their job, and nothing else."""
    for rule in await automations.list_rules(ha):
        if not rule.entity_id or not rule.alias.startswith(OWN) or not _done(ha, rule.entity_id):
            continue
        try:
            config = await automations.get_rule_config(ha, rule.id)
            if (config.get("actions") or [None])[-1] == SELF_OFF:
                await automations.delete_rule(ha, rule.id)
                log.info("deleted finished reminder %s", rule.entity_id)
        except (HAError, KeyError) as e:  # one that fails must not keep the others
            log.warning("cannot delete finished reminder %s: %r", rule.entity_id, e)


class Cleaner:
    """Runs delete_done when an automation ends, and on every (re)connect for those that ended meanwhile."""

    def __init__(self, ha: HAClient):
        self._ha, self._wake = ha, asyncio.Event()
        ha.add_state_listener(self._on_state)
        ha.add_connect_listener(self._wake.set)
        self._task = asyncio.create_task(self._run())

    def _on_state(self, entity_id: str) -> None:
        if entity_id.startswith("automation.") and _done(self._ha, entity_id):
            self._wake.set()

    async def _run(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            try:
                await delete_done(self._ha)
            except Exception as e:  # HA busy or gone: the next wake-up retries
                log.warning("reminder cleanup failed: %r", e)

    def close(self) -> None:
        self._task.cancel()
