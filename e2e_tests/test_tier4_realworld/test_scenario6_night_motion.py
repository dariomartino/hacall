"""Tier 4: Scenario 6 - Night Motion Critical Intrusion Alert.

Exercises:
- E2E-T4-SCN-06: Motion detected while hup_dormo sleep mode is active.
"""
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario6_night_motion(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    Scenario 6: Motion detected in corridor while Dario is asleep (hup_dormo active).
    Verifies: Critical VoIP alert -> Immediate Answer -> Urgent AI Warning ->
    User approves defensive action -> Arm home + Turn on lights executed.
    """
    # 1. Preconditions: sleep mode active, no motion
    await mock_ha.set_state("input_boolean.hup_dormo", "on")
    await mock_ha.set_state("binary_sensor.motion_corridoio_xiaomi_occupancy", "off")

    # 2. Stimulus: motion sensor triggers
    await mock_ha.set_state("binary_sensor.motion_corridoio_xiaomi_occupancy", "on")

    # 3. Critical priority FCM push received
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "night_motion_sleep_mode"
    assert fcm_msg.priority == "critical"
    call_id = fcm_msg.call_id

    # 4. Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 5. User speaks urgent command
    await android_client.send_user_transcript("Attiva subito allarme e luci")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert proposed["requires_confirmation"] is True

    # 6. User confirms
    await android_client.send_user_transcript("Confermo, procedi subito!")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 7. Assert Home Assistant executed emergency defense services (both alarm and lights)
    mock_ha.assert_service_called("alarm_control_panel", "arm_home")
    mock_ha.assert_service_called("light", "turn_on")

    # 8. Clean termination
    await android_client.hang_up(reason="conversation_complete")
