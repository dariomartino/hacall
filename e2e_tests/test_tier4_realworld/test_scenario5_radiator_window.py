"""Tier 4: Scenario 5 - Radiator Shutoff When Window Open.

Exercises:
- E2E-T4-SCN-05: Window open with active thermostatic radiator valve.
"""
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario5_radiator_window(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    Scenario 5: Kitchen window open with radiator valve in heating mode.
    Verifies: Trigger -> FCM Push -> Connect -> Verbal Command to Shut Valve ->
    Confirmation -> Valve set to off.
    """
    # 1. Preconditions
    await mock_ha.set_state("climate.termosifone_sala", "heat", {"temperature": 21.0})
    await mock_ha.set_state("cover.serranda_cucina_finestra", "closed")

    # 2. Stimulus: window opens
    await mock_ha.set_state("cover.serranda_cucina_finestra", "open")

    # 3. Assert incoming VoIP push arrives
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "thermostats_window_open"
    assert fcm_msg.priority == "medium"
    call_id = fcm_msg.call_id

    # 4. Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 5. User speaks to turn off radiator
    await android_client.send_user_transcript("Spegni il termosifone della sala")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert "climate" in proposed["service"]
    assert proposed["requires_confirmation"] is True

    # 6. Affirmative verbal confirmation
    await android_client.send_user_transcript("Sì, spegnilo subito.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 7. Assert Home Assistant executed climate.turn_off on matching valve
    mock_ha.assert_service_called("climate", "turn_off", "climate.termosifone_sala")
    rad_st = await mock_ha.get_state("climate.termosifone_sala")
    assert rad_st is not None
    assert rad_st.state == "off"

    # 8. Clean hang up
    await android_client.hang_up(reason="conversation_complete")
