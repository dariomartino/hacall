"""Entity -> name/area/device/device_class map from the HA registries (same WS commands as automations)."""
from dataclasses import dataclass

from hacall.ha import HAClient


@dataclass
class EntityInfo:
    entity_id: str
    name: str
    area: str | None
    device_id: str | None
    device_class: str | None


async def load_registry(ha: HAClient) -> dict[str, EntityInfo]:
    ents = {e["entity_id"]: e for e in await ha.command({"type": "config/entity_registry/list"})}
    devs = {d["id"]: d.get("area_id") for d in await ha.command({"type": "config/device_registry/list"})}
    areas = {a["area_id"]: a["name"] for a in await ha.command({"type": "config/area_registry/list"})}
    out = {}
    for s in ha.all_states():
        eid = s["entity_id"]
        e = ents.get(eid) or {}
        attrs = s.get("attributes") or {}
        out[eid] = EntityInfo(
            eid, attrs.get("friendly_name") or e.get("name") or e.get("original_name") or eid,
            areas.get(e.get("area_id") or devs.get(e.get("device_id"))), e.get("device_id"),
            attrs.get("device_class") or e.get("device_class") or e.get("original_device_class"))
    return out
