"""Feature 3: Trigger Evaluation Engine (T1-TRG) Test Cases."""
import asyncio
import pytest
import httpx

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier1
async def test_trigger_condition_equality_matching(
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-TRG-01: Equality (eq) Condition Trigger Matching."""
    rule_id = "test_trg_eq_01"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Equality Rule",
        "enabled": True,
        "priority": "medium",
        "conditions": [{"entity_id": "person.dario", "operator": "eq", "value": "not_home"}],
        "prompt": "Dario non è a casa",
    })
    await mock_ha.set_state("person.dario", "home")
    assert mock_fcm.get_message_count() == 0

    await mock_ha.set_state("person.dario", "not_home")
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == rule_id


@pytest.mark.tier1
async def test_trigger_condition_numeric_comparison(
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-TRG-02: Numeric Comparison (gt, lt) Condition Matching."""
    rule_id = "test_trg_num_02"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Power Limit",
        "enabled": True,
        "priority": "high",
        "conditions": [{"entity_id": "sensor.power_main", "operator": "gt", "value": 100.0}],
        "prompt": "Consumo elevato",
    })
    await mock_ha.set_state("sensor.power_main", "50.0")
    assert mock_fcm.get_message_count() == 0

    await mock_ha.set_state("sensor.power_main", "250.0")
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == rule_id


@pytest.mark.tier1
async def test_trigger_duration_persistence(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-TRG-03: Duration Persistence (for_seconds) Trigger Timing."""
    backend_server.app.state.duration_scale = 0.05
    rule_id = "test_trg_dur_03"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Persistence Rule",
        "enabled": True,
        "priority": "high",
        "conditions": [{"entity_id": "climate.split_dur", "operator": "neq", "value": "off", "for_seconds": 2}],
        "prompt": "Persistence test",
    })
    await mock_ha.set_state("climate.split_dur", "cool")
    # At t=0s, timer is sleeping
    assert mock_fcm.get_message_count() == 0
    # Wait for scaled duration (2 * 0.05 = 0.10s)
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == rule_id
    backend_server.app.state.duration_scale = 0.0


@pytest.mark.tier1
async def test_trigger_cooldown_suppression(
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-TRG-04: Cooldown Timer Suppression."""
    rule_id = "test_trg_cool_04"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Cooldown Rule",
        "enabled": True,
        "cooldown_seconds": 60,
        "conditions": [{"entity_id": "binary_sensor.leak", "operator": "eq", "value": "on"}],
        "prompt": "Leak test",
    })
    # First trigger: fires
    await mock_ha.set_state("binary_sensor.leak", "on")
    msg1 = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg1.rule_id == rule_id
    mock_fcm.clear()

    # Immediate second trigger: suppressed by cooldown
    await mock_ha.set_state("binary_sensor.leak", "off")
    await mock_ha.set_state("binary_sensor.leak", "on")
    await asyncio.sleep(0.05)
    assert mock_fcm.get_message_count() == 0


@pytest.mark.tier1
async def test_trigger_multi_condition_and_logic(
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-TRG-05: Multi-Condition AND Logic Evaluation."""
    rule_id = "test_trg_and_05"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "AND Rule",
        "enabled": True,
        "conditions": [
            {"entity_id": "climate.split_multi", "operator": "neq", "value": "off"},
            {"entity_id": "person.dario", "operator": "eq", "value": "not_home"},
        ],
        "prompt": "Multi test",
    })
    # C1 True, C2 False
    await mock_ha.set_state("climate.split_multi", "cool")
    await mock_ha.set_state("person.dario", "home")
    assert mock_fcm.get_message_count() == 0

    # C1 True, C2 True -> Fires
    await mock_ha.set_state("person.dario", "not_home")
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == rule_id
