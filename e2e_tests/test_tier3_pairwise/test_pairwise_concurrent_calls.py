"""Tier 3: Pairwise Combinations - Concurrent Calls & Priority Queuing.

Covers:
- E2E-T3-XFC-03: Multiple Concurrent Triggers with Priority Queue Scheduling
- E2E-T3-XFC-06: Trigger Flapping Suppression During Active Call Session
"""
import asyncio
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier3
async def test_multiple_concurrent_triggers_priority_queue_scheduling(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """
    E2E-T3-XFC-03: Multiple Concurrent Triggers with Priority Queue Scheduling.
    Critical priority events take precedence over pending low priority events.
    """
    mock_fcm.clear()
    # 1. Trigger low priority and critical priority simultaneously
    await mock_ha.set_state("input_select.fase_lavasciuga", "Finito")
    await mock_ha.set_state("binary_sensor.antiallagamento_vaso_kumquat_alarm_1", "on")

    # Critical event must be received
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.priority == "critical"
    assert msg.rule_id == "kumquat_flood_alarm"


@pytest.mark.tier3
async def test_trigger_flapping_suppression_during_active_call(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    E2E-T3-XFC-06: Trigger Flapping Suppression During Active Call Session.
    Prevents spawning duplicate call dispatches for the same entity while a call is active.
    """
    # 1. Initiate active call for AC
    call_id = "test_flap_suppress_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 2. Clear initial FCM messages
    mock_fcm.clear()

    # 3. Flap AC state during active call (suppressed by rule cooldown)
    await mock_ha.set_state("climate.gree_ac_sala_sala", "off")
    await mock_ha.set_state("climate.gree_ac_sala_sala", "cool")

    await asyncio.sleep(0.05)
    assert mock_fcm.get_message_count() == 0

    await android_client.hang_up()
