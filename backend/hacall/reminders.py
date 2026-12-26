"""Spoken reminders on the Echos (TECHO5 firmware): at a time, or when something happens in the house.

A plain time is kept by the Echo itself. Anything that depends on the house becomes an HA automation
that sets the same reminder on the Echo when it fires. One-shot automations switch themselves off,
and the Cleaner deletes them.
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
MAX_TEXT = 200
MAX_CANDIDATES = 15
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # date.weekday() order
DAY_SETS = {"daily": WEEKDAYS, "weekdays": WEEKDAYS[:5], "weekends": WEEKDAYS[5:]}
ON_OFF = frozenset({"binary_sensor", "switch", "light", "input_boolean"})
ALIAS = "⏰ Promemoria · "
# Last action of a one-shot reminder, and how the Cleaner recognises it.
SELF_OFF = {"action": "automation.turn_off", "target": {"entity_id": "{{ this.entity_id }}"},
            "data": {"stop_actions": False}}
HIDDEN = ("input_text.", "text.")  # may hold secrets (the alarm code): never offered as candidates


class ReminderError(Exception):
    """Refused; the message is Italian and tells the AI what to fix."""


async def devices(ha: HAClient) -> list[str]:
    """ESPHome nodes that can hold a reminder, e.g. echo_studio."""
    services = (await ha.command({"type": "get_services"}) or {}).get("esphome", {})
    return sorted(s.removesuffix(SUFFIX) for s in services if s.endswith(SUFFIX))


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


def _automation(ha: HAClient, device: str, text: str, args: dict,
                schedule: tuple[time, date | list[str]] | None) -> dict:
    only_if = args.get("only_if") or []
    if not isinstance(only_if, list):
        raise ReminderError("only_if deve essere una lista")
    conditions = [_condition(ha, c, "only_if") for c in only_if]
    actions = [{"action": f"esphome.{device}{SUFFIX}",
                "data": {"time": "in 1 minute", "days": "once", "label": text, "ring_on": ""}}]
    once = args.get("repeat") is not True
    if schedule:
        clock, day = schedule
        trigger = {"trigger": "time", "at": f"{clock:%H:%M}:00"}
        once = isinstance(day, date)
        if once:  # only_if moves into the actions: when it is false that day, the automation is over all the same
            actions = [{"if": conditions, "then": actions}]
            conditions = [{"condition": "template",
                           "value_template": "{{ now().date().isoformat() == '%s' }}" % day.isoformat()}]
        else:
            conditions.insert(0, {"condition": "time", "weekday": day})
    else:
        trigger = _trigger(ha, args["when"])
    if once:  # last, so a reminder the Echo missed (offline) stays armed
        actions.append(SELF_OFF)
    return {"alias": f"{ALIAS}{text[:60]}",
            "description": f"Creato a voce in chiamata: \"{text}\" su {device}."
                           + (" Si elimina da solo dopo il primo avviso." if once else ""),
            "triggers": [trigger], "conditions": conditions, "actions": actions, "mode": "single"}


async def set_reminder(ha: HAClient, known: list[str], args: dict, now: datetime,
                       on_start: Callable[[], None] = lambda: None) -> dict:
    """Set the reminder the AI asked for; raises ReminderError (nothing set) or HAError.

    on_start runs once the request is valid, right before HA may act.
    """
    # The text goes into an HA action, where braces would run as a template.
    text = re.sub(r"[{}]", "", args["text"]).strip()[:MAX_TEXT] if isinstance(args.get("text"), str) else ""
    if not text:
        raise ReminderError("manca il testo del promemoria")
    device = args.get("device")
    if device not in known:
        raise ReminderError("device deve essere uno tra: " + ", ".join(known))
    schedule = _schedule(args, now)
    if bool(schedule) == bool(args.get("when")):
        raise ReminderError("indica o un orario (time o in_minutes) o un evento (when), non entrambi: "
                            "per un orario con condizioni usa only_if")
    if schedule and not args.get("only_if"):
        clock, day = schedule
        days = day.isoformat() if isinstance(day, date) else ",".join(day)
        on_start()
        # return_response: without it HA does not report a reminder the Echo refused
        result = await ha.command({"type": "call_service", "domain": "esphome", "service": device + SUFFIX,
                                   "service_data": {"time": f"{clock:%H:%M}", "days": days, "label": text,
                                                    "ring_on": ""}, "return_response": True})
        if not ((result or {}).get("response") or {}).get("id"):
            raise HAError("l'Echo non ha confermato il promemoria")
        return {"status": "executed", "time": f"{clock:%H:%M}", "days": days}
    config = _automation(ha, device, text, args, schedule)
    only_if = config["actions"][0].get("if", [])
    if err := await automations.validate(ha, config["triggers"], config["conditions"] + only_if):
        raise ReminderError(f"Home Assistant rifiuta la condizione: {err}")
    on_start()
    await automations.create_automation(ha, config)
    out = {"status": "executed", "note": "quando scatta, l'Echo suona entro 1-2 minuti"}
    if schedule:
        out |= {"time": f"{schedule[0]:%H:%M}",
                "days": schedule[1].isoformat() if isinstance(schedule[1], date) else ",".join(schedule[1])}
    elif _already_true(ha, config["triggers"][0]):
        out["warning"] = "la condizione è già vera adesso: il promemoria scatterà solo la prossima volta. Dillo a Dario"
    return out


def _done(ha: HAClient, entity_id: str) -> bool:
    """Off after having run: one switched off by hand before it ever fired is kept."""
    st = ha.get_state(entity_id) or {}
    return st.get("state") == "off" and bool((st.get("attributes") or {}).get("last_triggered"))


async def delete_done(ha: HAClient) -> None:
    """Delete the one-shot reminder automations that already did their job, and nothing else."""
    for rule in await automations.list_rules(ha):
        if not rule.entity_id or not rule.alias.startswith(ALIAS) or not _done(ha, rule.entity_id):
            continue
        config = await automations.get_rule_config(ha, rule.id)
        if (config.get("actions") or [None])[-1] == SELF_OFF:
            await automations.delete_rule(ha, rule.id)
            log.info("deleted finished reminder %s", rule.entity_id)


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
