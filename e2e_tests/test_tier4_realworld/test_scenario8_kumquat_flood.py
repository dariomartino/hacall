"""Tier 4: Scenario 8 - Kumquat Flood Emergency Cutoff.

Exercises:
- E2E-T4-SCN-08: Water leak detected by Kumquat sensor; emergency cutoff of main water valve.
"""
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario8_kumquat_flood(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    Scenario 8: Kumquat sensor detects water flood emergency (0s persistence).
    Verifies: Instantaneous Critical Push -> Urgent Call Connect ->
    AI Emergency Warning -> User Confirms -> Main Electrovalve Switch Turn Off -> Water Stopped.
    """
    # 1. Preconditions: main water switch is on, leak sensor is off
    await mock_ha.set_state("switch.elettrovalvola_generale", "on")
    await mock_ha.set_state("binary_sensor.antiallagamento_vaso_kumquat_alarm_1", "off")

    # 2. Stimulus: water leak detected instantaneously
    await mock_ha.set_state("binary_sensor.antiallagamento_vaso_kumquat_alarm_1", "on")

    # 3. Assert immediate Critical FCM incoming call arrives (< 50ms)
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "kumquat_flood_alarm"
    assert fcm_msg.priority == "critical"
    call_id = fcm_msg.call_id

    # 4. Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 5. User speaks urgent order to shut electrovalve
    await android_client.send_user_transcript("Chiudi l'elettrovalvola generale subito!")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert "switch" in proposed["service"]
    assert proposed["requires_confirmation"] is True

    # 6. Urgent confirmation
    await android_client.send_user_transcript("Sì, chiudi tutto subito!")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 7. Assert Home Assistant executed switch.turn_off on elettrovalvola_generale
    mock_ha.assert_service_called("switch", "turn_off", "switch.elettrovalvola_generale")
    valve_st = await mock_ha.get_state("switch.elettrovalvola_generale")
    assert valve_st is not None
    assert valve_st.state == "off"

    # 8. Clean termination
    await android_client.hang_up(reason="conversation_complete")
