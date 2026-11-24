"""Unit and simulation tests for Dario's 8 preconfigured triggers."""

import asyncio
import pytest
from src.ha_client import MockHAClient
from src.models import Priority
from src.preconfigured_triggers import get_dario_preconfigured_triggers
from src.trigger_engine import TriggerEngine


def test_preconfigured_count():
    """Verify that exactly 8 preconfigured triggers are defined."""
    triggers = get_dario_preconfigured_triggers()
    assert len(triggers) == 8


def test_preconfigured_rule_ids():
    """Verify that all 8 rules have exact expected IDs and are unique."""
    triggers = get_dario_preconfigured_triggers()
    expected_ids = {
        "gree_ac_away",
        "alarmo_disarmed_away",
        "covers_open_rain_or_night",
        "laundry_cycle_finished",
        "thermostats_window_open",
        "night_motion_sleep_mode",
        "irrigation_rain_predicted",
        "kumquat_flood_alarm",
    }
    found_ids = {r.id for r in triggers}
    assert found_ids == expected_ids
    assert len(found_ids) == 8


def test_preconfigured_required_fields():
    """Verify that every rule has required metadata, conditions, and prompt templates."""
    triggers = get_dario_preconfigured_triggers()
    for rule in triggers:
        assert rule.id, "Rule must have a valid ID"
        assert rule.name, f"Rule {rule.id} must have a name"
        assert rule.priority in (Priority.LOW, Priority.MEDIUM, Priority.HIGH, Priority.CRITICAL)
        assert rule.cooldown_seconds > 0, f"Rule {rule.id} must have cooldown > 0"
        assert len(rule.conditions) > 0, f"Rule {rule.id} must have at least one condition"
        assert rule.prompt_template is not None, f"Rule {rule.id} must have prompt_template"
        assert rule.prompt_template.user_prompt_template, f"Rule {rule.id} prompt template cannot be empty"
        assert len(rule.allowed_actions) > 0, f"Rule {rule.id} must define allowed actions"


def test_gree_ac_entities():
    """Verify Gree AC trigger monitors Dario's split units."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["gree_ac_away"]
    all_targets = []
    for action in rule.allowed_actions:
        all_targets.extend(action.target_entities)

    expected_ac_splits = [
        "climate.cucina_gree_ac_cucina_kitchen",
        "climate.gree_ac_letto_letto",
        "climate.gree_ac_sala_sala",
        "climate.gree_ac_studio_studio",
    ]
    for ac in expected_ac_splits:
        assert ac in all_targets


def test_alarmo_entities():
    """Verify Alarmo trigger monitors Casa and Garage panels."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["alarmo_disarmed_away"]
    panel_entities = [c.entity_id for c in rule.conditions if "alarm_control_panel" in c.entity_id]
    assert "alarm_control_panel.casa" in panel_entities

    all_action_targets = []
    for action in rule.allowed_actions:
        all_action_targets.extend(action.target_entities)
    assert "alarm_control_panel.casa" in all_action_targets
    assert "alarm_control_panel.garage" in all_action_targets


def test_covers_entities():
    """Verify covers trigger monitors covers and sun/rain."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["covers_open_rain_or_night"]
    entities = {c.entity_id for c in rule.conditions}
    assert "cover.serranda_sala_grande" in entities
    assert "sun.sun" in entities


def test_laundry_entities():
    """Verify laundry trigger monitors laundry state helper."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["laundry_cycle_finished"]
    entities = {c.entity_id for c in rule.conditions}
    assert "input_select.fase_lavasciuga" in entities


def test_thermostats_entities():
    """Verify thermostatic radiator trigger monitors climate and window."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["thermostats_window_open"]
    entities = {c.entity_id for c in rule.conditions}
    assert "climate.termosifone_sala" in entities
    assert "cover.serranda_cucina_finestra" in entities


def test_night_motion_entities():
    """Verify night motion trigger monitors hup_dormo and motion sensor."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["night_motion_sleep_mode"]
    assert rule.priority == Priority.CRITICAL
    entities = {c.entity_id for c in rule.conditions}
    assert "input_boolean.hup_dormo" in entities
    assert "binary_sensor.motion_corridoio_xiaomi_occupancy" in entities


def test_irrigation_entities():
    """Verify irrigation trigger monitors irrigation valve work state."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["irrigation_rain_predicted"]
    entities = {c.entity_id for c in rule.conditions}
    assert "binary_sensor.irrigazione_piante_nord_valve_work_state" in entities
    assert "binary_sensor.pioggia_rilevata" in entities


def test_kumquat_flood_entities():
    """Verify Kumquat flood trigger monitors flood sensor 1."""
    triggers = {r.id: r for r in get_dario_preconfigured_triggers()}
    rule = triggers["kumquat_flood_alarm"]
    assert rule.priority == Priority.CRITICAL
    entities = {c.entity_id for c in rule.conditions}
    assert "binary_sensor.antiallagamento_vaso_kumquat_alarm_1" in entities


def test_prompt_formatting():
    """Verify that all user prompt templates format without syntax error."""
    triggers = get_dario_preconfigured_triggers()
    sample_context = {
        "active_ac_list": "Sala, Cucina",
        "unarmed_zones": "Casa, Garage",
        "cause_description": "notte inoltrata",
        "room_name": "Sala",
        "detected_room": "Corridoio",
        "detected_time": "03:15",
        "irrigation_valves": "Nord, Sud",
        "rain_chance": "80",
    }
    for rule in triggers:
        tpl = rule.prompt_template.user_prompt_template
        # Check that safe formatting or placeholder extraction works
        formatted = tpl.format_map(type("DictWithDefaults", (dict,), {"__missing__": lambda self, k: f"[{k}]"})())
        assert len(formatted) > 0


@pytest.mark.asyncio
async def test_simulate_kumquat_flood_event(mock_ha_client: MockHAClient):
    """Simulate Kumquat flood event and verify immediate trigger firing."""
    engine = TriggerEngine(mock_ha_client)
    for rule in get_dario_preconfigured_triggers():
        engine.register_rule(rule)

    fired = []

    async def on_fired(rule, ctx):
        fired.append((rule.id, rule.priority, ctx))

    engine.on_trigger(on_fired)

    # Inject water leak event
    await mock_ha_client.set_state("binary_sensor.antiallagamento_vaso_kumquat_alarm_1", "on")

    assert len(fired) == 1
    assert fired[0][0] == "kumquat_flood_alarm"
    assert fired[0][1] == Priority.CRITICAL


@pytest.mark.asyncio
async def test_simulate_night_motion_event(mock_ha_client: MockHAClient):
    """Simulate motion detection while hup_dormo is active."""
    engine = TriggerEngine(mock_ha_client)
    for rule in get_dario_preconfigured_triggers():
        engine.register_rule(rule)

    fired = []

    async def on_fired(rule, ctx):
        fired.append((rule.id, rule.priority))

    engine.on_trigger(on_fired)

    # 1. Hup dormo on, but no motion -> No trigger
    await mock_ha_client.set_state("input_boolean.hup_dormo", "on")
    await mock_ha_client.set_state("binary_sensor.motion_corridoio_xiaomi_occupancy", "off")
    assert len(fired) == 0

    # 2. Motion detected -> Fires critical trigger
    await mock_ha_client.set_state("binary_sensor.motion_corridoio_xiaomi_occupancy", "on")
    assert len(fired) == 1
    assert fired[0][0] == "night_motion_sleep_mode"
    assert fired[0][1] == Priority.CRITICAL


@pytest.mark.asyncio
async def test_simulate_laundry_event(mock_ha_client: MockHAClient):
    """Simulate laundry cycle completion."""
    engine = TriggerEngine(mock_ha_client)
    for rule in get_dario_preconfigured_triggers():
        engine.register_rule(rule)

    fired = []

    async def on_fired(rule, ctx):
        fired.append((rule.id, rule.priority))

    engine.on_trigger(on_fired)

    await mock_ha_client.set_state("input_select.fase_lavasciuga", "Lavaggio")
    assert len(fired) == 0

    await mock_ha_client.set_state("input_select.fase_lavasciuga", "Finito")
    assert len(fired) == 1
    assert fired[0][0] == "laundry_cycle_finished"
    assert fired[0][1] == Priority.LOW


@pytest.mark.asyncio
async def test_simulate_irrigation_rain_event(mock_ha_client: MockHAClient):
    """Simulate irrigation running while rain is detected."""
    engine = TriggerEngine(mock_ha_client)
    for rule in get_dario_preconfigured_triggers():
        engine.register_rule(rule)

    fired = []

    async def on_fired(rule, ctx):
        fired.append((rule.id, rule.priority))

    engine.on_trigger(on_fired)

    # 1. Valve on, but rain is off -> No trigger
    await mock_ha_client.set_state("binary_sensor.irrigazione_piante_nord_valve_work_state", "on")
    await mock_ha_client.set_state("binary_sensor.pioggia_rilevata", "off")
    assert len(fired) == 0

    # 2. Rain detected -> Fires medium priority trigger
    await mock_ha_client.set_state("binary_sensor.pioggia_rilevata", "on")
    assert len(fired) == 1
    assert fired[0][0] == "irrigation_rain_predicted"
    assert fired[0][1] == Priority.MEDIUM
