"""Unit tests for tool calling and Home Assistant function mapping."""

import pytest
from src.models import ActionDefinition, ToolCall
from src.preconfigured_triggers import get_dario_preconfigured_triggers
from src.tool_mapper import parse_tool_call


@pytest.fixture
def dario_actions():
    actions = []
    for r in get_dario_preconfigured_triggers():
        actions.extend(r.allowed_actions)
    return actions


def test_parse_tool_call_double_underscore(dario_actions):
    tc = ToolCall(
        name="climate__turn_off",
        arguments={"entity_id": "climate.gree_ac_sala_sala"},
    )
    req = parse_tool_call(tc, dario_actions)
    assert req.domain == "climate"
    assert req.service == "turn_off"
    assert req.target_entities == ["climate.gree_ac_sala_sala"]
    # climate.turn_off is in CRITICAL_SERVICES -> requires_confirmation = True
    assert req.requires_confirmation is True


def test_parse_tool_call_dot_notation(dario_actions):
    tc = ToolCall(
        name="light.turn_on",
        arguments={"entity_id": ["light.corridoio", "light.sala"]},
    )
    req = parse_tool_call(tc, dario_actions)
    assert req.domain == "light"
    assert req.service == "turn_on"
    assert len(req.target_entities) == 2
    assert "light.corridoio" in req.target_entities


def test_parse_tool_call_call_service_generic():
    tc = ToolCall(
        name="call_service",
        arguments={
            "domain": "switch",
            "service": "turn_off",
            "entity_id": "switch.irrigazione",
        },
    )
    req = parse_tool_call(tc)
    assert req.domain == "switch"
    assert req.service == "turn_off"
    assert req.target_entities == ["switch.irrigazione"]
    assert req.requires_confirmation is False


def test_critical_domain_alarm_panel_forces_confirmation():
    tc = ToolCall(
        name="alarm_control_panel__arm_away",
        arguments={"entity_id": "alarm_control_panel.casa"},
    )
    req = parse_tool_call(tc)
    assert req.domain == "alarm_control_panel"
    assert req.requires_confirmation is True


def test_critical_domain_lock_forces_confirmation():
    tc = ToolCall(
        name="lock__unlock",
        arguments={"entity_id": "lock.porta_blindata"},
    )
    req = parse_tool_call(tc)
    assert req.domain == "lock"
    assert req.requires_confirmation is True


def test_critical_service_covers_forces_confirmation():
    tc_close = ToolCall(name="cover__close_cover", arguments={"entity_id": "cover.sala"})
    assert parse_tool_call(tc_close).requires_confirmation is True

    tc_open = ToolCall(name="cover__open_cover", arguments={"entity_id": "cover.sala"})
    assert parse_tool_call(tc_open).requires_confirmation is True


def test_preconfigured_action_matching_inherits_targets_and_data(dario_actions):
    # Action gree_turn_off_all matches climate.turn_off
    tc = ToolCall(name="climate__turn_off", arguments={})
    req = parse_tool_call(tc, dario_actions)
    assert req.action_name is not None
    assert len(req.target_entities) == 4
    assert "climate.gree_ac_sala_sala" in req.target_entities


def test_preconfigured_action_merges_service_data(dario_actions):
    # Action gree_set_eco has service_data {"temperature": 26.0}
    tc = ToolCall(name="climate__set_temperature", arguments={})
    req = parse_tool_call(tc, dario_actions)
    assert req.service_data.get("temperature") == 26.0
