"""ha_voice_call_request event payload: validation into a CallRequest."""
import uuid
from dataclasses import dataclass, field
from typing import Literal

from hacall.tools import TARGET_KEYS, AllowedAction

LEVEL_RANK = {"info": 0, "normale": 1, "urgente": 2}
MAX_TITLE, MAX_CONTEXT = 120, 2000


@dataclass
class Condition:
    entity_id: str
    state: str


@dataclass
class CallRequest:
    id: str
    title: str
    context: str
    level: Literal["info", "normale", "urgente"]
    dedupe_key: str
    created_at: float
    entities: list[str] = field(default_factory=list)
    allowed_actions: list[AllowedAction] = field(default_factory=list)
    resolved_when: list[Condition] = field(default_factory=list)
    voice_profile: str | None = None
    automation_id: str | None = None
    status: str = "new"
    notified_at: float | None = None
    call_id: str | None = None
    outcome: str | None = None  # human-readable, Italian


def _str(v, field_: str, max_len: int | None = None, required: bool = False) -> str:
    if not isinstance(v, str):
        raise ValueError(f"{field_}: must be a string")
    v = v.strip()
    if required and not v:
        raise ValueError(f"{field_}: required")
    if max_len and len(v) > max_len:
        raise ValueError(f"{field_}: longer than {max_len} characters")
    return v


def _list(v, field_: str) -> list:
    if not isinstance(v, list):
        raise ValueError(f"{field_}: must be a list")
    return v


def _action(a, i: int) -> AllowedAction:
    f = f"allowed_actions[{i}]"
    if not isinstance(a, dict):
        raise ValueError(f"{f}: must be an object")
    service = _str(a.get("service"), f"{f}.service", required=True)
    if service.count(".") != 1:
        raise ValueError(f"{f}.service: must be domain.service")
    data = a.get("data") or {}
    if not isinstance(data, dict):
        raise ValueError(f"{f}.data: must be an object")
    if bad := TARGET_KEYS & set(data):
        raise ValueError(f"{f}.data: target keys not allowed: {sorted(bad)}")
    auto_ok = a.get("auto_ok", False)
    if not isinstance(auto_ok, bool):
        raise ValueError(f"{f}.auto_ok: must be a boolean")
    return AllowedAction(service, _str(a.get("entity_id"), f"{f}.entity_id", required=True), data, auto_ok)


def _condition(c, i: int) -> Condition:
    f = f"resolved_when[{i}]"
    if not isinstance(c, dict):
        raise ValueError(f"{f}: must be an object")
    return Condition(_str(c.get("entity_id"), f"{f}.entity_id", required=True).lower(),
                     _str(c.get("state"), f"{f}.state", required=True))


def parse_request(data: dict, automation_id: str | None, now: float) -> CallRequest:
    title = _str(data.get("title"), "title", MAX_TITLE, required=True)
    level = data.get("level", "normale")
    if not isinstance(level, str) or level not in LEVEL_RANK:
        raise ValueError("level: must be info, normale or urgente")
    vp = data.get("voice_profile")
    if vp is not None:
        vp = _str(vp, "voice_profile")
    dedupe = data.get("dedupe_key")
    dedupe = _str(dedupe, "dedupe_key", required=True) if dedupe is not None else (automation_id or title)
    return CallRequest(
        id=uuid.uuid4().hex, title=title, context=_str(data.get("context", ""), "context", MAX_CONTEXT),
        level=level, dedupe_key=dedupe, created_at=now,
        entities=[_str(e, "entities", required=True).lower() for e in _list(data.get("entities", []), "entities")],
        allowed_actions=[_action(a, i) for i, a in enumerate(_list(data.get("allowed_actions", []), "allowed_actions"))],
        resolved_when=[_condition(c, i) for i, c in enumerate(_list(data.get("resolved_when", []), "resolved_when"))],
        voice_profile=vp or None, automation_id=automation_id)
