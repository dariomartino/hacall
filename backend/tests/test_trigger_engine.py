"""Unit tests for the Trigger Evaluation Engine."""

import asyncio
from datetime import datetime, timedelta, timezone
import pytest
from src.ha_client import MockHAClient
from src.models import (
    ConditionOperator,
    ConditionType,
    Priority,
    TriggerCondition,
    TriggerRule,
)
from src.trigger_engine import TriggerEngine


# ---------------------------------------------------------------------------
# Operator Tests
# ---------------------------------------------------------------------------


def test_eval_eq_string(trigger_engine: TriggerEngine):
    """Test equality with strings, case-insensitivity, and whitespace handling."""
    assert trigger_engine.evaluate_condition_operator("Home", ConditionOperator.EQ, "home") is True
    assert trigger_engine.evaluate_condition_operator(" OFF ", ConditionOperator.EQ, "off") is True
    assert trigger_engine.evaluate_condition_operator("armed_away", ConditionOperator.EQ, "disarmed") is False


def test_eval_eq_numeric(trigger_engine: TriggerEngine):
    """Test numeric equality coercion."""
    assert trigger_engine.evaluate_condition_operator("21.5", ConditionOperator.EQ, 21.5) is True
    assert trigger_engine.evaluate_condition_operator("21.50", ConditionOperator.EQ, "21.5") is True
    assert trigger_engine.evaluate_condition_operator("22", ConditionOperator.EQ, 22.0) is True
    assert trigger_engine.evaluate_condition_operator("21.5", ConditionOperator.EQ, 22.0) is False


def test_eval_eq_boolean(trigger_engine: TriggerEngine):
    """Test boolean/on/off comparison."""
    assert trigger_engine.evaluate_condition_operator("on", ConditionOperator.EQ, "on") is True
    assert trigger_engine.evaluate_condition_operator("off", ConditionOperator.EQ, "on") is False


def test_eval_neq(trigger_engine: TriggerEngine):
    """Test inequality operator."""
    assert trigger_engine.evaluate_condition_operator("away", ConditionOperator.NEQ, "home") is True
    assert trigger_engine.evaluate_condition_operator("home", ConditionOperator.NEQ, "home") is False


def test_eval_gt_numeric(trigger_engine: TriggerEngine):
    """Test greater than operator with numbers."""
    assert trigger_engine.evaluate_condition_operator("25.4", ConditionOperator.GT, 20.0) is True
    assert trigger_engine.evaluate_condition_operator("15.0", ConditionOperator.GT, 20.0) is False
    assert trigger_engine.evaluate_condition_operator("20.0", ConditionOperator.GT, 20.0) is False


def test_eval_gt_non_numeric_graceful(trigger_engine: TriggerEngine):
    """Test that non-numeric states like 'unavailable' return False without raising."""
    assert trigger_engine.evaluate_condition_operator("unavailable", ConditionOperator.GT, 20.0) is False
    assert trigger_engine.evaluate_condition_operator("unknown", ConditionOperator.GT, 20.0) is False
    assert trigger_engine.evaluate_condition_operator(None, ConditionOperator.GT, 20.0) is False


def test_eval_gte_boundary(trigger_engine: TriggerEngine):
    """Test greater than or equal boundary conditions."""
    assert trigger_engine.evaluate_condition_operator("20.0", ConditionOperator.GTE, 20.0) is True
    assert trigger_engine.evaluate_condition_operator("19.99", ConditionOperator.GTE, 20.0) is False


def test_eval_lt_numeric(trigger_engine: TriggerEngine):
    """Test less than operator."""
    assert trigger_engine.evaluate_condition_operator("1.8", ConditionOperator.LT, 2.0) is True
    assert trigger_engine.evaluate_condition_operator("2.5", ConditionOperator.LT, 2.0) is False
    assert trigger_engine.evaluate_condition_operator("unavailable", ConditionOperator.LT, 2.0) is False


def test_eval_lte_boundary(trigger_engine: TriggerEngine):
    """Test less than or equal boundary conditions."""
    assert trigger_engine.evaluate_condition_operator("2.0", ConditionOperator.LTE, 2.0) is True
    assert trigger_engine.evaluate_condition_operator("2.01", ConditionOperator.LTE, 2.0) is False


def test_eval_in_list(trigger_engine: TriggerEngine):
    """Test set membership with list."""
    assert trigger_engine.evaluate_condition_operator("heat", ConditionOperator.IN, ["heat", "auto"]) is True
    assert trigger_engine.evaluate_condition_operator("cool", ConditionOperator.IN, ["heat", "auto"]) is False


def test_eval_in_csv_string(trigger_engine: TriggerEngine):
    """Test set membership with comma-separated values."""
    assert trigger_engine.evaluate_condition_operator("heat", ConditionOperator.IN, "heat, auto, cool") is True
    assert trigger_engine.evaluate_condition_operator("dry", ConditionOperator.IN, "heat, auto, cool") is False


def test_eval_in_scalar_string(trigger_engine: TriggerEngine):
    """Test set membership with scalar string (exact match, no false substring match)."""
    assert trigger_engine.evaluate_condition_operator("off", ConditionOperator.IN, "off") is True
    assert trigger_engine.evaluate_condition_operator(" OFF ", ConditionOperator.IN, "off") is True
    # "off" should NOT match "offline" via substring
    assert trigger_engine.evaluate_condition_operator("off", ConditionOperator.IN, "offline") is False
    assert trigger_engine.evaluate_condition_operator("line", ConditionOperator.IN, "offline") is False


def test_eval_not_in(trigger_engine: TriggerEngine):
    """Test inverted set membership."""
    assert trigger_engine.evaluate_condition_operator("off", ConditionOperator.NOT_IN, ["heat", "auto"]) is True
    assert trigger_engine.evaluate_condition_operator("heat", ConditionOperator.NOT_IN, ["heat", "auto"]) is False
    assert trigger_engine.evaluate_condition_operator(None, ConditionOperator.NOT_IN, ["heat", "auto"]) is True


def test_eval_template(trigger_engine: TriggerEngine):
    """Test Jinja2 template condition."""
    tpl = "{{ value | float > 21.0 }}"
    assert trigger_engine.evaluate_condition_operator(22.5, ConditionOperator.TEMPLATE, tpl) is True
    assert trigger_engine.evaluate_condition_operator(19.0, ConditionOperator.TEMPLATE, tpl) is False


@pytest.mark.asyncio
async def test_eval_attribute(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test condition evaluating specific entity attribute."""
    await mock_ha_client.set_state("climate.living_room", "cool", {"current_temperature": 25.5})

    cond = TriggerCondition(
        entity_id="climate.living_room",
        attribute="current_temperature",
        operator=ConditionOperator.GT,
        value=24.0,
    )
    assert (await trigger_engine.evaluate_condition(cond)) is True

    # Missing attribute returns False
    cond_missing = TriggerCondition(
        entity_id="climate.living_room",
        attribute="target_humidity",
        operator=ConditionOperator.GT,
        value=50.0,
    )
    assert (await trigger_engine.evaluate_condition(cond_missing)) is False


# ---------------------------------------------------------------------------
# Duration Tests (for_seconds)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_duration_immediate(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that for_seconds=0 fires immediately upon matching state change."""
    fired = []

    async def on_fired(rule, ctx):
        fired.append((rule.id, ctx))

    trigger_engine.on_trigger(on_fired)

    rule = TriggerRule(
        id="test_immediate",
        name="Immediate Test",
        conditions=[
            TriggerCondition(
                entity_id="binary_sensor.flood",
                operator=ConditionOperator.EQ,
                value="on",
                for_seconds=0,
            )
        ],
    )
    trigger_engine.register_rule(rule)

    await mock_ha_client.set_state("binary_sensor.flood", "on")
    assert len(fired) == 1
    assert fired[0][0] == "test_immediate"


@pytest.mark.asyncio
async def test_duration_delayed(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that for_seconds > 0 waits for the duration before firing."""
    fired = []

    async def on_fired(rule, ctx):
        fired.append(rule.id)

    trigger_engine.on_trigger(on_fired)

    rule = TriggerRule(
        id="test_delayed",
        name="Delayed Test",
        conditions=[
            TriggerCondition(
                entity_id="person.dario",
                operator=ConditionOperator.EQ,
                value="not_home",
                for_seconds=1,  # 1 second for fast unit test
            )
        ],
    )
    trigger_engine.register_rule(rule)

    await mock_ha_client.set_state("person.dario", "not_home")
    # Immediately after state change: should NOT have fired yet
    assert len(fired) == 0

    # Wait 0.4s: still not fired
    await asyncio.sleep(0.4)
    assert len(fired) == 0

    # Wait another 0.8s (total > 1.0s): should fire
    await asyncio.sleep(0.8)
    assert len(fired) == 1
    assert fired[0] == "test_delayed"


@pytest.mark.asyncio
async def test_duration_flapping_resets(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that state flapping cancels the active duration timer."""
    fired = []

    async def on_fired(rule, ctx):
        fired.append(rule.id)

    trigger_engine.on_trigger(on_fired)

    rule = TriggerRule(
        id="test_flapping",
        name="Flapping Test",
        conditions=[
            TriggerCondition(
                entity_id="door.contact",
                operator=ConditionOperator.EQ,
                value="open",
                for_seconds=1,
            )
        ],
    )
    trigger_engine.register_rule(rule)

    # Condition becomes True at t=0
    await mock_ha_client.set_state("door.contact", "open")
    await asyncio.sleep(0.5)

    # Flaps to False at t=0.5: should cancel timer
    await mock_ha_client.set_state("door.contact", "closed")
    await asyncio.sleep(0.7)  # If timer wasn't cancelled, it would have fired at t=1.0
    assert len(fired) == 0

    # Becomes True again: timer starts afresh
    await mock_ha_client.set_state("door.contact", "open")
    await asyncio.sleep(0.5)
    assert len(fired) == 0  # not yet 1s
    await asyncio.sleep(0.7)
    assert len(fired) == 1


@pytest.mark.asyncio
async def test_duration_rule_disabled_cancels(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that disabling a rule cancels its pending duration task."""
    fired = []

    async def on_fired(rule, ctx):
        fired.append(rule.id)

    trigger_engine.on_trigger(on_fired)

    rule = TriggerRule(
        id="test_disable",
        name="Disable Test",
        conditions=[
            TriggerCondition(
                entity_id="sensor.temp",
                operator=ConditionOperator.GT,
                value=30.0,
                for_seconds=1,
            )
        ],
    )
    trigger_engine.register_rule(rule)

    await mock_ha_client.set_state("sensor.temp", "35.0")
    await asyncio.sleep(0.3)

    # Disable rule
    trigger_engine.set_rule_enabled("test_disable", False)

    # Wait past duration
    await asyncio.sleep(1.0)
    assert len(fired) == 0


# ---------------------------------------------------------------------------
# Cooldown Tests (cooldown_seconds)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cooldown_suppression_and_bypass(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that cooldown prevents re-triggering and manual test bypasses it."""
    fired = []

    async def on_fired(rule, ctx):
        fired.append(rule.id)

    trigger_engine.on_trigger(on_fired)

    rule = TriggerRule(
        id="test_cooldown",
        name="Cooldown Test",
        cooldown_seconds=100,  # long cooldown
        conditions=[
            TriggerCondition(
                entity_id="sensor.motion",
                operator=ConditionOperator.EQ,
                value="on",
                for_seconds=0,
            )
        ],
    )
    trigger_engine.register_rule(rule)

    # First fire: succeeds
    await mock_ha_client.set_state("sensor.motion", "on")
    assert len(fired) == 1

    # Second event immediately: suppressed by cooldown
    await mock_ha_client.set_state("sensor.motion", "off")
    await mock_ha_client.set_state("sensor.motion", "on")
    assert len(fired) == 1  # Still 1, suppressed!

    # Manual test trigger: bypasses cooldown
    success = await trigger_engine.manual_trigger("test_cooldown")
    assert success is True
    assert len(fired) == 2  # Bypassed!


@pytest.mark.asyncio
async def test_runtime_monotonic_cooldown_recorded(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that runtime state changes record and respect monotonic cooldown without wall clock."""
    rule = TriggerRule(
        id="test_mono_cooldown",
        name="Monotonic Cooldown Test",
        cooldown_seconds=60,
        conditions=[
            TriggerCondition(
                entity_id="binary_sensor.test_pir",
                operator=ConditionOperator.EQ,
                value="on",
            )
        ],
    )
    trigger_engine.register_rule(rule)
    fired = []

    async def on_fired(r, c):
        fired.append(r.id)

    trigger_engine.on_trigger(on_fired)

    await mock_ha_client.set_state("binary_sensor.test_pir", "on")
    assert len(fired) == 1
    assert "test_mono_cooldown" in trigger_engine._last_triggered_monotonic
    assert trigger_engine._last_triggered_monotonic["test_mono_cooldown"] > 0
    assert trigger_engine._is_on_cooldown(rule, current_time=None) is True


@pytest.mark.asyncio
async def test_duration_worker_rule_unregistered_safeguard(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that removing a rule during duration wait prevents trigger dispatch."""
    fired = []

    async def on_fired(r, c):
        fired.append(r.id)

    trigger_engine.on_trigger(on_fired)

    rule = TriggerRule(
        id="test_unregister_mid_duration",
        name="Unregister Test",
        conditions=[
            TriggerCondition(
                entity_id="sensor.humidity",
                operator=ConditionOperator.GT,
                value=80.0,
                for_seconds=1,
            )
        ],
    )
    trigger_engine.register_rule(rule)
    await mock_ha_client.set_state("sensor.humidity", "90.0")
    await asyncio.sleep(0.2)

    trigger_engine.unregister_rule("test_unregister_mid_duration")
    await asyncio.sleep(1.0)
    assert len(fired) == 0


# ---------------------------------------------------------------------------
# Composite Rules & Priority
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_multi_condition_and_logic(mock_ha_client: MockHAClient, trigger_engine: TriggerEngine):
    """Test that rule with multiple conditions requires ALL conditions to match."""
    fired = []

    async def on_fired(rule, ctx):
        fired.append(rule.priority)

    trigger_engine.on_trigger(on_fired)

    rule = TriggerRule(
        id="test_composite",
        name="Composite Rule",
        priority=Priority.CRITICAL,
        conditions=[
            TriggerCondition(entity_id="person.dario", operator=ConditionOperator.NEQ, value="home"),
            TriggerCondition(entity_id="alarm.casa", operator=ConditionOperator.EQ, value="disarmed"),
        ],
    )
    trigger_engine.register_rule(rule)

    # 1. Condition 1 True, Condition 2 False -> No trigger
    await mock_ha_client.set_state("person.dario", "not_home")
    await mock_ha_client.set_state("alarm.casa", "armed_away")
    assert len(fired) == 0

    # 2. Both Conditions True -> Trigger fires with CRITICAL priority
    await mock_ha_client.set_state("alarm.casa", "disarmed")
    assert len(fired) == 1
    assert fired[0] == Priority.CRITICAL
