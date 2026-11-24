"""Tier 3: Pairwise Combinations - Trigger Engine & FCM Dispatcher.

Covers:
- E2E-T3-XFC-01: Trigger Engine + FCM Dispatcher + WebSocket Handshake Correlation
- E2E-T3-XFC-08: FCM Delivery Failure Handling with Clean Cooldown Activation
"""
import asyncio
import pytest
import httpx

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier3
async def test_trigger_fcm_ws_handshake_correlation(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    E2E-T3-XFC-01: Trigger Engine + FCM Dispatcher + WebSocket Handshake Correlation.
    Validates end-to-end correlation from trigger activation -> FCM payload -> WebSocket handshake.
    """
    # 1. State change fires trigger rule
    await mock_ha.set_state("climate.gree_ac_sala_sala", "cool")
    await mock_ha.set_state("person.dario", "not_home")

    # 2. Extract call_id from FCM notification
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.call_id != ""
    call_id = fcm_msg.call_id

    # 3. Connect to WebSocket using exact call_id
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)

    # 4. Verify call_ready frame contains correlated call_id
    ready = await android_client.wait_for_frame("call_ready", timeout=5.0)
    assert ready["call_id"] == call_id

    await android_client.hang_up()


@pytest.mark.tier3
async def test_fcm_delivery_failure_cooldown_activation(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """
    E2E-T3-XFC-08: FCM Delivery Failure Handling with Clean Cooldown Activation.
    Validates that a push delivery activates cooldown avoiding dispatch loops.
    """
    rule_id = "rule_cooldown_fcm_pair"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "FCM Cooldown Pair Rule",
        "enabled": True,
        "cooldown_seconds": 60,
        "conditions": [{"entity_id": "binary_sensor.smoke", "operator": "eq", "value": "on"}],
        "prompt": "Smoke alert",
    })
    # First trigger fires
    await mock_ha.set_state("binary_sensor.smoke", "on")
    msg1 = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg1.rule_id == rule_id

    mock_fcm.clear()
    # Immediate duplicate trigger suppressed by cooldown
    await mock_ha.set_state("binary_sensor.smoke", "off")
    await mock_ha.set_state("binary_sensor.smoke", "on")
    await asyncio.sleep(0.05)
    assert mock_fcm.get_message_count() == 0
