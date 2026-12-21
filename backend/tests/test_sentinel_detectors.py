from datetime import datetime

from hacall.ha import HAClient
from hacall.sentinel import detectors as d
from hacall.sentinel.registry import IGNORE_LABEL, EntityInfo, load_registry
from tests.fake_ha import TOKEN

NOW = 100_000.0
CFG = d.SentinelConfig()


def snap(ents: dict, night: bool = False) -> d.Snapshot:
    """ents: eid -> (state, minutes_in_state, area, device_id, device_class[, attrs])."""
    states, since, reg = {}, {}, {}
    for eid, (st, mins, area, dev, dc, *attrs) in ents.items():
        states[eid] = {"entity_id": eid, "state": st, "attributes": (attrs[0] if attrs else {})}
        since[eid] = NOW - mins * 60
        reg[eid] = EntityInfo(eid, eid.split(".")[1].replace("_", " ").title(), area, dev, dc)
    return d.Snapshot(states, since, NOW, datetime(2026, 11, 26, 3, 0), night, reg)


def test_window_open_with_climate_same_area():
    s = snap({"binary_sensor.finestra_cucina": ("on", 20, "Cucina", None, "window"),
              "climate.cucina": ("heat", 60, "Cucina", None, None)})
    [c] = d.window_open_climate(s, CFG)
    assert c.level == "normale" and c.subject == "binary_sensor.finestra_cucina"
    assert c.title == "Finestra aperta in Cucina con il termosifone acceso"
    assert set(c.entities) == {"binary_sensor.finestra_cucina", "climate.cucina"}
    assert c.resolved_when == [{"entity_id": "binary_sensor.finestra_cucina", "state": "off"}]
    assert "20 minuti" in c.context
    # not yet past the threshold, or climate off
    assert d.window_open_climate(snap({"binary_sensor.finestra_cucina": ("on", 10, "Cucina", None, "window"),
                                       "climate.cucina": ("heat", 60, "Cucina", None, None)}), CFG) == []
    assert d.window_open_climate(snap({"binary_sensor.finestra_cucina": ("on", 20, "Cucina", None, "window"),
                                       "climate.cucina": ("off", 60, "Cucina", None, None)}), CFG) == []


AC, RAD = {"hvac_modes": ["off", "cool", "heat"]}, {"hvac_modes": ["off", "auto", "heat"]}


def mixed(season=None, ac=True):
    """Window open and nobody home, a radiator (and an AC) in "heat"; season = input_select.stato_clima."""
    ents = {"person.dario": ("not_home", 30, None, None, None),
            "binary_sensor.finestra": ("on", 20, "Studio", None, "window"),
            "climate.termo": ("heat", 60, "Studio", None, None, RAD)}
    if ac:
        ents["climate.gree"] = ("heat", 60, "Studio", None, None, AC)
    if season:
        ents["input_select.stato_clima"] = (season, 60, None, None, None)
    return snap(ents)


def test_radiators_not_in_use_are_not_reported():
    [c] = d.window_open_climate(mixed("Freddo"), CFG)
    assert c.title == "Finestra aperta in Studio con il climatizzatore acceso"
    assert c.entities == ["binary_sensor.finestra", "climate.gree"]
    assert "il climatizzatore Gree è in modalità heat (riscaldamento)" in c.context and "Termo" not in c.context
    [c] = d.away_left_on(mixed("Freddo"), CFG)
    assert c.entities == ["climate.gree"] and "climatizzatore Gree (Studio): heat" in c.context
    assert d.window_open_climate(mixed("Freddo", ac=False), CFG) == []
    assert d.away_left_on(mixed("Freddo", ac=False), CFG) == []


def test_radiators_reported_when_in_use_or_season_unknown():
    for season in ("Caldo", "unavailable", None):
        [c] = d.window_open_climate(mixed(season), CFG)
        assert c.title == "Finestra aperta in Studio con climatizzatore e termosifone accesi"
        assert set(c.entities) == {"binary_sensor.finestra", "climate.gree", "climate.termo"}
        assert "il termosifone Termo è in modalità heat (riscaldamento)" in c.context
        [c] = d.window_open_climate(mixed(season, ac=False), CFG)
        assert c.title == "Finestra aperta in Studio con il termosifone acceso"
        [c] = d.away_left_on(mixed(season, ac=False), CFG)
        assert c.entities == ["climate.termo"] and "termosifone Termo (Studio): heat" in c.context


def test_window_open_other_area_no_candidate():
    s = snap({"binary_sensor.finestra_cucina": ("on", 20, "Cucina", None, "window"),
              "climate.salotto": ("heat", 60, "Salotto", None, None),
              "binary_sensor.finestra_x": ("on", 20, None, None, "window"),
              "climate.x": ("heat", 60, None, None, None)})
    assert d.window_open_climate(s, CFG) == []


def test_away_left_on_lists_items():
    s = snap({"person.dario": ("not_home", 30, None, None, None),
              "light.salotto": ("on", 30, "Salotto", None, None),
              "light.bagno": ("off", 30, "Bagno", None, None),
              "cover.garage": ("open", 30, None, None, "garage"),
              "switch.forno": ("on", 30, "Cucina", "dev1", None),
              "sensor.forno_power": ("1500", 30, "Cucina", "dev1", "power"),
              "switch.lampada": ("on", 30, None, "dev2", None),
              "sensor.lampada_power": ("5", 30, None, "dev2", "power")})
    [c] = d.away_left_on(s, CFG)
    assert c.level == "normale" and c.subject == "home"
    assert set(c.entities) == {"light.salotto", "cover.garage", "switch.forno"}
    assert "Salotto" in c.context and "Forno" in c.context and "Lampada" not in c.context
    assert c.resolved_when == [{"entity_id": "person.dario", "state": "home"}]
    # away too briefly, or someone home
    s.since["person.dario"] = NOW - 5 * 60
    assert d.away_left_on(s, CFG) == []
    s.since["person.dario"] = NOW - 30 * 60
    s.states["person.dario"]["state"] = "home"
    assert d.away_left_on(s, CFG) == []
    s.states["person.dario"]["state"] = "unavailable"  # HA restarting: not known to be away
    assert d.away_left_on(s, CFG) == []


def test_away_named_zone_counts_as_away():
    s = snap({"person.dario": ("Lavoro", 30, None, None, None), "person.anna": ("not_home", 30, None, None, None),
              "light.salotto": ("on", 30, "Salotto", None, None)})
    [c] = d.away_left_on(s, CFG)
    assert c.entities == ["light.salotto"]


def test_away_detector_needs_person_entities():
    s = snap({"light.salotto": ("on", 30, "Salotto", None, None)})
    assert d.away_left_on(s, CFG) == []


def test_safety_alarm_immediate():
    s = snap({"binary_sensor.fumo_cucina": ("on", 0, "Cucina", None, "smoke"),
              "binary_sensor.acqua": ("off", 0, "Bagno", None, "moisture"),
              "siren.casa": ("on", 0, None, None, None),
              "alarm_control_panel.casa": ("triggered", 0, None, None, None),
              "binary_sensor.finestra": ("on", 0, "Cucina", None, "window")})
    cs = {c.subject: c for c in d.safety_alarm(s, CFG)}
    assert set(cs) == {"binary_sensor.fumo_cucina", "siren.casa", "alarm_control_panel.casa"}
    assert all(c.level == "urgente" for c in cs.values())
    assert "Cucina" in cs["binary_sensor.fumo_cucina"].title
    assert cs["alarm_control_panel.casa"].resolved_when == [{"entity_id": "alarm_control_panel.casa",
                                                               "state": "disarmed"}]
    assert cs["siren.casa"].resolved_when == [{"entity_id": "siren.casa", "state": "off"}]


def test_door_open_night_only_at_night():
    ents = {"binary_sensor.porta_ingresso": ("on", 15, "Ingresso", None, "door"),
            "cover.cancello": ("open", 15, None, None, "gate"),
            "binary_sensor.porta_breve": ("on", 5, "Ingresso", None, "door")}
    assert d.door_open_night(snap(ents, night=False), CFG) == []
    cs = {c.subject: c for c in d.door_open_night(snap(ents, night=True), CFG)}
    assert set(cs) == {"binary_sensor.porta_ingresso", "cover.cancello"}
    assert cs["cover.cancello"].resolved_when == [{"entity_id": "cover.cancello", "state": "closed"}]
    assert cs["binary_sensor.porta_ingresso"].level == "normale"


def test_critical_unavailable_after_threshold():
    s = snap({"lock.ingresso": ("unavailable", 40, "Ingresso", None, None),
              "valve.acqua": ("unavailable", 10, None, None, None),
              "binary_sensor.fumo": ("unavailable", 40, None, None, "smoke"),
              "binary_sensor.finestra": ("unavailable", 40, None, None, "window"),
              "light.x": ("unavailable", 40, None, None, None)})
    cs = {c.subject: c for c in d.critical_unavailable(s, CFG)}
    assert set(cs) == {"lock.ingresso", "binary_sensor.fumo"}
    assert cs["lock.ingresso"].level == "normale"


def test_low_battery_only_critical_devices():
    s = snap({"sensor.fumo_battery": ("5", 60, "Cucina", "dev1", "battery"),
              "binary_sensor.fumo": ("off", 60, "Cucina", "dev1", "smoke"),
              "sensor.telecomando_battery": ("3", 60, None, "dev2", "battery"),
              "light.x": ("off", 60, None, "dev2", None),
              "sensor.serratura_battery": ("50", 60, None, "dev3", "battery"),
              "lock.ingresso": ("locked", 60, None, "dev3", None)})
    [c] = d.low_battery(s, CFG)
    assert c.subject == "sensor.fumo_battery" and c.level == "info"
    assert "5%" in c.title or "5%" in c.context


def test_detectors_and_labels_cover_all():
    assert set(d.DETECTORS) == set(d.LABELS) == {
        "window_open_climate", "away_left_on", "safety_alarm", "door_open_night",
        "critical_unavailable", "low_battery"}


def test_config_from_settings_defaults():
    class S:
        sentinel_window_open_min = 5
    c = d.SentinelConfig.from_settings(S())
    assert c.window_open_min == 5 and c.battery_pct == 10 and c.disabled_detectors == []


async def test_registry_area_from_device(fake_ha):
    fake_ha.add_state("binary_sensor.f", "on", {"friendly_name": "Finestra", "device_class": "window"})
    fake_ha.add_state("sensor.b", "5", {"friendly_name": "Batteria"})
    fake_ha.add_state("light.z", "off")
    fake_ha.areas = [{"area_id": "k", "name": "Cucina"}, {"area_id": "s", "name": "Salotto"}]
    fake_ha.devices = [{"id": "d1", "area_id": "k"}]
    fake_ha.entity_registry = [
        {"entity_id": "binary_sensor.f", "device_id": "d1", "area_id": None, "device_class": None,
         "original_device_class": "door"},
        {"entity_id": "sensor.b", "device_id": "d1", "area_id": "s", "device_class": None,
         "original_device_class": "battery"}]
    c = HAClient(fake_ha.url, TOKEN)
    await c.start()
    try:
        reg = await load_registry(c)
    finally:
        await c.stop()
    assert reg["binary_sensor.f"] == EntityInfo("binary_sensor.f", "Finestra", "Cucina", "d1", "window")
    assert reg["sensor.b"] == EntityInfo("sensor.b", "Batteria", "Salotto", "d1", "battery")
    assert reg["light.z"] == EntityInfo("light.z", "light.z", None, None, None, registered=False)


def _ignore(s, *eids):
    for e in eids:
        s.registry[e].labels = [IGNORE_LABEL]
    return s


def test_ignored_entities_skipped_as_subject_and_item():
    ents = {"binary_sensor.porta_lavastoviglie": ("on", 20, "Cucina", None, "door"),
            "climate.cucina": ("heat", 60, "Cucina", None, None)}
    assert d.window_open_climate(_ignore(snap(ents), "binary_sensor.porta_lavastoviglie"), CFG) == []
    assert d.window_open_climate(_ignore(snap(ents), "climate.cucina"), CFG) == []
    away = {"person.dario": ("not_home", 30, None, None, None),
            "light.salotto": ("on", 30, "Salotto", None, None),
            "light.bagno": ("on", 30, "Bagno", None, None)}
    [c] = d.away_left_on(_ignore(snap(away), "light.bagno"), CFG)
    assert c.entities == ["light.salotto"] and "Bagno" not in c.context
    assert d.away_left_on(_ignore(snap(away), "light.bagno", "light.salotto"), CFG) == []


def test_watched_entities_include_ignored_but_not_safety_only():
    s = _ignore(snap({"binary_sensor.porta": ("off", 1, None, None, "door"),
                      "binary_sensor.fumo": ("off", 1, None, None, "smoke"),
                      "binary_sensor.moto": ("off", 1, None, None, "motion"),
                      "light.a": ("off", 1, None, None, None),
                      "cover.tenda": ("open", 1, None, None, "curtain"),
                      "lock.ingresso": ("locked", 1, None, None, None),
                      "siren.s": ("off", 1, None, None, None),
                      "switch.forno": ("off", 1, None, "d1", None),
                      "sensor.forno_w": ("0", 1, None, "d1", "power"),
                      "switch.presa": ("off", 1, None, "d2", None),
                      "sensor.t": ("20", 1, None, None, "temperature")}), "light.a")
    # safety sensors and critical devices are never muted by the label, so the app does not list them
    assert sorted(d.watched(s.states, s.registry)) == ["binary_sensor.porta", "light.a", "switch.forno"]


def test_ignore_label_never_mutes_safety():
    s = _ignore(snap({"binary_sensor.fumo": ("on", 0, None, None, "smoke"),
                      "lock.ingresso": ("unavailable", 40, None, "dl", None),
                      "sensor.lock_batt": ("5", 1, None, "dl", "battery")}),
                "binary_sensor.fumo", "lock.ingresso")
    assert [c.subject for c in d.safety_alarm(s, CFG)] == ["binary_sensor.fumo"]
    assert [c.subject for c in d.critical_unavailable(s, CFG)] == ["lock.ingresso"]
    assert [c.subject for c in d.low_battery(s, CFG)] == ["sensor.lock_batt"]


def test_ignored_person_still_counts_as_home():
    s = _ignore(snap({"person.dario": ("not_home", 30, None, None, None),
                      "person.ospite": ("home", 30, None, None, None),
                      "light.salotto": ("on", 30, "Salotto", None, None)}), "person.ospite")
    assert d.away_left_on(s, CFG) == []


async def test_registry_keeps_label_names(fake_ha):
    fake_ha.add_state("light.a", "off")
    fake_ha.labels = [{"label_id": "sentinel_ignora", "name": IGNORE_LABEL}, {"label_id": "x", "name": "Mia"}]
    fake_ha.entity_registry = [{"entity_id": "light.a", "labels": ["x", "sentinel_ignora"]}]
    c = HAClient(fake_ha.url, TOKEN)
    await c.start()
    try:
        reg = await load_registry(c)
    finally:
        await c.stop()
    assert reg["light.a"].labels == ["Mia", IGNORE_LABEL]
