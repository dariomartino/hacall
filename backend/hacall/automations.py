"""HA automations created from the app: label, config REST, registries, entity catalog."""
import asyncio
import uuid
from dataclasses import dataclass

from hacall.ha import HAClient, HAError

LABEL = "ha_voice_call"
VISIBLE_LABEL = "Chiamata: visibile"  # shows an entity to the call AI without exposing it to Assist
REGISTER_TIMEOUT = 10.0
REGISTER_POLL = 0.25


@dataclass
class Rule:
    id: str
    entity_id: str | None
    alias: str
    description: str
    enabled: bool
    last_triggered: str | None


async def ensure_label(ha: HAClient, name: str = LABEL) -> str:
    for lab in await ha.command({"type": "config/label_registry/list"}):
        if lab["name"] == name:
            return lab["label_id"]
    return (await ha.command({"type": "config/label_registry/create", "name": name}))["label_id"]


async def visible_entities(ha: HAClient) -> set[str]:
    """Entities carrying VISIBLE_LABEL; the label is made by hand in HA, never here."""
    label = next((lab["label_id"] for lab in await ha.command({"type": "config/label_registry/list"})
                  if lab["name"] == VISIBLE_LABEL), None)
    if label is None:
        return set()
    return {e["entity_id"] for e in await ha.command({"type": "config/entity_registry/list"})
            if label in (e.get("labels") or [])}


async def _entry(ha: HAClient, rule_id: str) -> dict | None:
    for e in await ha.command({"type": "config/entity_registry/list"}):
        if e.get("platform") == "automation" and e.get("unique_id") == rule_id:
            return e
    return None


def _rule(ha: HAClient, rid: str, eid: str | None, config: dict) -> Rule:
    st = ha.get_state(eid) if eid else None
    return Rule(rid, eid, config.get("alias", ""), config.get("description", ""),
                bool(st and st["state"] == "on"),
                (st or {}).get("attributes", {}).get("last_triggered"))


async def create_automation(ha: HAClient, config: dict) -> Rule:
    rid = uuid.uuid4().hex
    label = await ensure_label(ha)
    await ha.rest("POST", f"/config/automation/config/{rid}", config)
    try:
        entry = None
        for _ in range(int(REGISTER_TIMEOUT / REGISTER_POLL)):
            entry = await _entry(ha, rid)
            if entry:
                break
            await asyncio.sleep(REGISTER_POLL)
        if not entry:
            raise HAError("automation_not_registered")
        labels = list(entry.get("labels") or [])
        if label not in labels:
            labels.append(label)
        await ha.command({"type": "config/entity_registry/update", "entity_id": entry["entity_id"],
                          "labels": labels})
    except Exception:
        try:  # never leave an unlabeled automation the app cannot see or delete
            await ha.rest("DELETE", f"/config/automation/config/{rid}")
        except HAError:
            pass
        raise
    return _rule(ha, rid, entry["entity_id"], config)


async def _labeled(ha: HAClient) -> list[dict]:
    label = await ensure_label(ha)
    return [e for e in await ha.command({"type": "config/entity_registry/list"})
            if e.get("platform") == "automation" and label in (e.get("labels") or [])]


async def _require(ha: HAClient, rule_id: str) -> dict:
    for e in await _labeled(ha):
        if e["unique_id"] == rule_id:
            return e
    raise KeyError(rule_id)


async def list_rules(ha: HAClient) -> list[Rule]:
    rules = []
    for e in await _labeled(ha):
        try:
            cfg = await ha.rest("GET", f"/config/automation/config/{e['unique_id']}")
        except HAError as err:
            if str(err) != "http 404":
                raise
            continue  # YAML-defined or just deleted: no editable config
        rules.append(_rule(ha, e["unique_id"], e["entity_id"], cfg or {}))
    return rules


async def get_rule_config(ha: HAClient, rule_id: str) -> dict:
    await _require(ha, rule_id)
    return await ha.rest("GET", f"/config/automation/config/{rule_id}")


async def set_enabled(ha: HAClient, rule_id: str, enabled: bool) -> None:
    e = await _require(ha, rule_id)
    await ha.call_service("automation", "turn_on" if enabled else "turn_off",
                          {"entity_id": e["entity_id"]})


async def delete_rule(ha: HAClient, rule_id: str) -> None:
    await _require(ha, rule_id)
    await ha.rest("DELETE", f"/config/automation/config/{rule_id}")


async def entity_catalog(ha: HAClient, exposed: set[str] | None, cap: int = 800) -> list[str]:
    ents = {e["entity_id"]: e for e in await ha.command({"type": "config/entity_registry/list"})}
    devs = {d["id"]: d.get("area_id") for d in await ha.command({"type": "config/device_registry/list"})}
    areas = {a["area_id"]: a["name"] for a in await ha.command({"type": "config/area_registry/list"})}
    states = [s for s in ha.all_states() if not exposed or s["entity_id"] in exposed]
    lines = []
    for s in states[:cap]:
        eid = s["entity_id"]
        e = ents.get(eid) or {}
        area = areas.get(e.get("area_id") or devs.get(e.get("device_id")), "")
        name = s.get("attributes", {}).get("friendly_name", eid)
        lines.append(f"{eid} — {name} — {area} — {s['state']}")
    return lines


async def validate(ha: HAClient, triggers: list, conditions: list) -> str | None:
    res = await ha.command({"type": "validate_config", "triggers": triggers, "conditions": conditions})
    for part in res.values():
        if not part.get("valid", True):
            return part.get("error") or "invalid"
    return None
