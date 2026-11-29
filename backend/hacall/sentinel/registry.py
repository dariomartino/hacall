"""Entity -> name/area/device/device_class map from the HA registries (same WS commands as automations)."""
from dataclasses import dataclass, field

from hacall.automations import ensure_label
from hacall.ha import HAClient

IGNORE_LABEL = "Sentinel: ignora"


@dataclass
class EntityInfo:
    entity_id: str
    name: str
    area: str | None
    device_id: str | None
    device_class: str | None
    labels: list[str] = field(default_factory=list)  # label names
    registered: bool = True  # has an entity registry entry (only those can be labeled)


async def load_registry(ha: HAClient) -> dict[str, EntityInfo]:
    ents = {e["entity_id"]: e for e in await ha.command({"type": "config/entity_registry/list"})}
    devs = {d["id"]: d.get("area_id") for d in await ha.command({"type": "config/device_registry/list"})}
    areas = {a["area_id"]: a["name"] for a in await ha.command({"type": "config/area_registry/list"})}
    labels = {lab["label_id"]: lab["name"] for lab in await ha.command({"type": "config/label_registry/list"})}
    out = {}
    for s in ha.all_states():
        eid = s["entity_id"]
        e = ents.get(eid) or {}
        attrs = s.get("attributes") or {}
        out[eid] = EntityInfo(
            eid, attrs.get("friendly_name") or e.get("name") or e.get("original_name") or eid,
            areas.get(e.get("area_id") or devs.get(e.get("device_id"))), e.get("device_id"),
            attrs.get("device_class") or e.get("device_class") or e.get("original_device_class"),
            [labels.get(lab, lab) for lab in e.get("labels") or []], eid in ents)
    return out


async def set_ignored(ha: HAClient, entity_id: str, ignored: bool, cache: dict[str, EntityInfo]) -> None:
    """Adds or removes the ignore label, keeping the other labels; updates the cache at once.
    KeyError: no entity registry entry (HA cannot label it)."""
    entry = next((e for e in await ha.command({"type": "config/entity_registry/list"})
                  if e["entity_id"] == entity_id), None)
    if entry is None:
        raise KeyError(entity_id)
    lid = await ensure_label(ha, IGNORE_LABEL)
    labels = [lab for lab in entry.get("labels") or [] if lab != lid] + ([lid] if ignored else [])
    await ha.command({"type": "config/entity_registry/update", "entity_id": entity_id, "labels": labels})
    if info := cache.get(entity_id):
        label_ignored(info, ignored)


def label_ignored(info: EntityInfo, ignored: bool) -> None:
    info.labels = [lab for lab in info.labels if lab != IGNORE_LABEL] + ([IGNORE_LABEL] if ignored else [])
