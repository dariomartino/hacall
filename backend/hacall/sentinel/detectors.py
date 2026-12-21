"""Deterministic Sentinel detectors: pure functions of a Snapshot (no I/O, no clock reads)."""
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Callable

from hacall.ha import RADIATORS_OFF, climate_kind
from hacall.sentinel.registry import IGNORE_LABEL, EntityInfo

AWAY_MIN = 10
SAFETY_CLASSES = {"moisture", "smoke", "gas", "carbon_monoxide", "safety"}
CRITICAL_CLASSES = {"moisture", "smoke", "gas", "carbon_monoxide"}
CRITICAL_DOMAINS = {"alarm_control_panel", "lock", "valve"}
INACTIVE = {"off", "unavailable", "unknown"}
# away = any state but home, named zones ("Lavoro") included; unknown/unavailable is not evidence of away
NOT_AWAY = {"home", "unavailable", "unknown"}
HVAC_MODES = {"heat": "riscaldamento", "cool": "raffreddamento", "dry": "deumidificazione",
              "fan_only": "ventilazione", "auto": "automatico", "heat_cool": "automatico"}


@dataclass
class SentinelConfig:
    enabled: bool = True
    disabled_detectors: list[str] = field(default_factory=list)
    window_open_min: int = 15
    door_night_min: int = 10
    unavailable_min: int = 30
    battery_pct: int = 10
    high_power_w: int = 200
    llm_per_hour: int = 20
    max_calls_per_week: int = 2

    @classmethod
    def from_settings(cls, s) -> "SentinelConfig":
        d = cls()
        return cls(**{f.name: getattr(s, f"sentinel_{f.name}", getattr(d, f.name)) for f in fields(cls)})


@dataclass
class Candidate:
    detector: str
    level: str
    subject: str
    title: str
    context: str
    entities: list[str]
    resolved_when: list[dict]


@dataclass
class Snapshot:
    states: dict[str, dict]
    since: dict[str, float]  # time the entity entered its current state
    now: float
    local_now: datetime
    night: bool
    registry: dict[str, EntityInfo]


# --- shared helpers ---

def _domain(eid: str) -> str:
    return eid.split(".", 1)[0]


def _state(s: Snapshot, eid: str) -> str:
    return (s.states.get(eid) or {}).get("state", "")


def _info(s: Snapshot, eid: str) -> EntityInfo:
    return s.registry.get(eid) or EntityInfo(eid, eid, None, None, None)


def _dc(s: Snapshot, eid: str) -> str | None:
    attrs = (s.states.get(eid) or {}).get("attributes") or {}
    return attrs.get("device_class") or _info(s, eid).device_class


def _name(s: Snapshot, eid: str) -> str:
    return _info(s, eid).name


def _minutes(s: Snapshot, eid: str) -> int:
    return int((s.now - s.since.get(eid, s.now)) // 60)


def _lasted(s: Snapshot, eid: str, minutes: float) -> bool:
    return s.now - s.since.get(eid, s.now) > minutes * 60


def _entities(s: Snapshot, domain: str, classes: set[str] | None = None, ignored: bool = False) -> list[str]:
    """ignored=False drops entities carrying the ignore label, as subjects and as items."""
    return [eid for eid in s.states if _domain(eid) == domain and (classes is None or _dc(s, eid) in classes)
            and (ignored or IGNORE_LABEL not in _info(s, eid).labels)]


def _kind(s: Snapshot, eid: str) -> str:
    return climate_kind(s.states[eid])


def _active_climates(s: Snapshot) -> list[str]:
    radiators_off = _state(s, RADIATORS_OFF[0]) == RADIATORS_OFF[1]
    return [c for c in _entities(s, "climate") if _state(s, c) not in INACTIVE
            and not (radiators_off and _kind(s, c) == "termosifone")]


def _mode(s: Snapshot, eid: str) -> str:
    st = _state(s, eid)
    return f"{st} ({HVAC_MODES[st]})" if st in HVAC_MODES else st


def _where(s: Snapshot, eid: str) -> str:
    """'in Cucina' when the area is known, else the entity name."""
    area = _info(s, eid).area
    return f"in {area}" if area else f"({_name(s, eid)})"


def _cand(detector: str, level: str, subject: str, title: str, context: str, entities: list[str],
          resolved: dict[str, str]) -> Candidate:
    return Candidate(detector, level, subject, title, context, entities,
                     [{"entity_id": e, "state": st} for e, st in resolved.items()])


# --- detectors ---

def window_open_climate(s: Snapshot, cfg: SentinelConfig) -> list[Candidate]:
    out = []
    for eid in _entities(s, "binary_sensor", {"window", "door"}):
        area = _info(s, eid).area
        if _state(s, eid) != "on" or not area or not _lasted(s, eid, cfg.window_open_min):
            continue
        climates = [c for c in _active_climates(s) if _info(s, c).area == area]
        if not climates:
            continue
        what = "Finestra aperta" if _dc(s, eid) == "window" else "Porta aperta"
        kinds = sorted({_kind(s, c) for c in climates})
        on = f"il {kinds[0]} acceso" if len(kinds) == 1 else "climatizzatore e termosifone accesi"
        modes = ", ".join(f"il {_kind(s, c)} {_name(s, c)} è in modalità {_mode(s, c)}" for c in climates)
        out.append(_cand("window_open_climate", "normale", eid, f"{what} in {area} con {on}",
                         f"{_name(s, eid)} in {area} è aperta da {_minutes(s, eid)} minuti mentre {modes}.",
                         [eid, *climates], {eid: "off"}))
    return out


def away_left_on(s: Snapshot, cfg: SentinelConfig) -> list[Candidate]:
    persons = _entities(s, "person", ignored=True)  # presence is evidence, not something to report
    if not persons or any(_state(s, p) in NOT_AWAY for p in persons):
        return []
    if not all(_lasted(s, p, AWAY_MIN) for p in persons):
        return []
    power = {}  # device_id -> highest power reading
    for p in _entities(s, "sensor", {"power"}):
        try:
            w = float(_state(s, p))
        except ValueError:
            continue
        dev = _info(s, p).device_id
        power[dev] = max(w, power.get(dev, w))
    items = _active_climates(s)
    items += [e for e in _entities(s, "light") if _state(s, e) == "on"]
    items += [e for e in _entities(s, "cover", {"garage", "gate"}) if _state(s, e) == "open"]
    items += [e for e in _entities(s, "switch") if _state(s, e) == "on"
              and _info(s, e).device_id and power.get(_info(s, e).device_id, 0) > cfg.high_power_w]
    if not items:
        return []
    desc = "; ".join(f"{_kind(s, e) + ' ' if _domain(e) == 'climate' else ''}{_name(s, e)}"
                     f"{' (' + _info(s, e).area + ')' if _info(s, e).area else ''}: {_state(s, e)}"
                     for e in items)
    away = min(_minutes(s, p) for p in persons)
    # shortcut: resolved_when is all-of, so with several persons it closes only when everyone is home
    return [_cand("away_left_on", "normale", "home", f"Nessuno in casa e {len(items)} cose accese",
                  f"Nessuno è in casa da {away} minuti. Accesi: {desc}.", items,
                  {p: "home" for p in persons})]


_SAFETY_WHAT = {"moisture": "Perdita d'acqua", "smoke": "Fumo rilevato", "gas": "Gas rilevato",
                "carbon_monoxide": "Monossido di carbonio rilevato", "safety": "Allarme sicurezza"}


def safety_alarm(s: Snapshot, cfg: SentinelConfig) -> list[Candidate]:
    # ignored=True: the ignore label never mutes safety ("Non segnalare più" covers a single false alarm)
    hits = [(e, _SAFETY_WHAT[_dc(s, e)], "off") for e in _entities(s, "binary_sensor", SAFETY_CLASSES, True)
            if _state(s, e) == "on"]
    hits += [(e, "Sirena attiva", "off") for e in _entities(s, "siren", None, True) if _state(s, e) == "on"]
    hits += [(e, "Allarme scattato", "disarmed") for e in _entities(s, "alarm_control_panel", None, True)
             if _state(s, e) == "triggered"]
    return [_cand("safety_alarm", "urgente", e, f"{what} {_where(s, e)}",
                  f"{what}: {_name(s, e)} {_where(s, e)} è nello stato '{_state(s, e)}'.", [e], {e: ok})
            for e, what, ok in hits]


def door_open_night(s: Snapshot, cfg: SentinelConfig) -> list[Candidate]:
    if not s.night:
        return []
    hits = [(e, "off") for e in _entities(s, "binary_sensor", {"door", "garage_door"}) if _state(s, e) == "on"]
    hits += [(e, "closed") for e in _entities(s, "cover", {"garage", "gate"}) if _state(s, e) == "open"]
    return [_cand("door_open_night", "normale", e, f"{_name(s, e)} aperta di notte {_where(s, e)}",
                  f"{_name(s, e)} {_where(s, e)} è aperta da {_minutes(s, e)} minuti, di notte.", [e], {e: ok})
            for e, ok in hits if _lasted(s, e, cfg.door_night_min)]


# equality-only resolved_when: "available again" is approximated by the domain's normal state
_NORMAL = {"binary_sensor": "off", "lock": "locked", "valve": "closed", "alarm_control_panel": "disarmed"}


def _critical(s: Snapshot) -> list[str]:
    # ignored=True: like safety_alarm, the ignore label never mutes critical devices
    return ([e for d in CRITICAL_DOMAINS for e in _entities(s, d, None, True)]
            + _entities(s, "binary_sensor", CRITICAL_CLASSES, True))


def critical_unavailable(s: Snapshot, cfg: SentinelConfig) -> list[Candidate]:
    return [_cand("critical_unavailable", "normale", e, f"{_name(s, e)} non disponibile {_where(s, e)}",
                  f"{_name(s, e)} {_where(s, e)} non risponde da {_minutes(s, e)} minuti: "
                  "potrebbe non proteggere la casa.", [e], {e: _NORMAL[_domain(e)]})
            for e in _critical(s) if _state(s, e) == "unavailable" and _lasted(s, e, cfg.unavailable_min)]


def low_battery(s: Snapshot, cfg: SentinelConfig) -> list[Candidate]:
    critical_devs = {_info(s, e).device_id for e in _critical(s)} - {None}
    out = []
    for e in _entities(s, "sensor", {"battery"}):
        try:
            pct = float(_state(s, e))
        except ValueError:
            continue
        if pct < cfg.battery_pct and _info(s, e).device_id in critical_devs:
            # shortcut: "back above threshold" is not an equality, so no resolved_when; the info level only notifies
            out.append(_cand("low_battery", "info", e, f"Batteria scarica: {_name(s, e)} {pct:g}%",
                             f"{_name(s, e)} {_where(s, e)} ha la batteria al {pct:g}%: va cambiata presto.",
                             [e], {}))
    return out


def watched(states: dict[str, dict], registry: dict[str, EntityInfo]) -> list[str]:
    """Entities the ignore label can mute, ignored ones included (the app's ignore list): those of
    window_open_climate, away_left_on and door_open_night. Safety and critical ones are never muted."""
    s = Snapshot(states, {}, 0.0, datetime.min, False, registry)
    power_devs = {_info(s, e).device_id for e in _entities(s, "sensor", {"power"}, True)} - {None}
    return [*_entities(s, "binary_sensor", {"window", "door", "garage_door"}, True),
            *(e for d in ("climate", "light") for e in _entities(s, d, None, True)),
            *(e for e in _entities(s, "switch", None, True) if _info(s, e).device_id in power_devs),
            *_entities(s, "cover", {"garage", "gate"}, True)]


DETECTORS: dict[str, Callable[[Snapshot, SentinelConfig], list[Candidate]]] = {
    "window_open_climate": window_open_climate,
    "away_left_on": away_left_on,
    "safety_alarm": safety_alarm,
    "door_open_night": door_open_night,
    "critical_unavailable": critical_unavailable,
    "low_battery": low_battery,
}

LABELS: dict[str, str] = {
    "window_open_climate": "Finestra aperta con clima acceso",
    "away_left_on": "Casa vuota con cose accese",
    "safety_alarm": "Allarme sicurezza",
    "door_open_night": "Porta aperta di notte",
    "critical_unavailable": "Dispositivo critico non disponibile",
    "low_battery": "Batteria scarica",
}
