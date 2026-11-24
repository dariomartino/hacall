"""Tier 4: Scenario 7 - Garden Irrigation Cancelled on Rain Forecast.

Exercises:
- E2E-T4-SCN-07: Irrigation activated but precipitation detected.
"""
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario7_irrigation_rain(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    Scenario 7: Garden irrigation turns on while rain is detected.
    Verifies: Trigger evaluation -> Medium FCM Push -> Connect ->
    AI Proposes Irrigation Turn Off -> Verbal Confirmation -> Irrigation switch turned off.
    """
    # 1. Preconditions
    await mock_ha.set_state("switch.irrigazione_piante_nord", "on")
    await mock_ha.set_state("binary_sensor.irrigazione_piante_nord_valve_work_state", "off")
    await mock_ha.set_state("binary_sensor.pioggia_rilevata", "on")

    # 2. Stimulus: irrigation valve starts working
    await mock_ha.set_state("binary_sensor.irrigazione_piante_nord_valve_work_state", "on")

    # 3. Assert incoming VoIP push arrives
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "irrigation_rain_predicted"
    assert fcm_msg.priority == "medium"
    call_id = fcm_msg.call_id

    # 4. Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 5. User speaks to cancel irrigation
    await android_client.send_user_transcript("Spegni l'irrigazione per favore")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert "switch" in proposed["service"]
    assert proposed["requires_confirmation"] is True

    # 6. Affirmative verbal confirmation
    await android_client.send_user_transcript("Sì, annulla l'irrigazione.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 7. Assert Home Assistant turned off irrigation switch
    mock_ha.assert_service_called("switch", "turn_off", "switch.irrigazione_piante_nord")
    sw_st = await mock_ha.get_state("switch.irrigazione_piante_nord")
    assert sw_st is not None
    assert sw_st.state == "off"

    # 8. Clean hang up
    await android_client.hang_up(reason="conversation_complete")
