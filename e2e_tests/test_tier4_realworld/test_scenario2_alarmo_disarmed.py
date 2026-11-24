"""Tier 4: Scenario 2 - Alarmo Disarmed When Leaving Home.

Exercises:
- E2E-T4-SCN-02: Alarmo Casa left disarmed while Dario leaves home for >1800s.
"""
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario2_alarmo_disarmed(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    Scenario 2: Alarmo Casa remains disarmed after Dario leaves home.
    Verifies: Trigger -> High-Priority Push -> Connect -> Verbal Proposal ->
    Confirmation Protocol -> arm_away Invocation -> HA Alarm State transitions to armed_away.
    """
    # 1. Preconditions
    await mock_ha.set_state("alarm_control_panel.casa", "disarmed")
    await mock_ha.set_state("person.dario", "home")

    # 2. Stimulus: Dario leaves home
    await mock_ha.set_state("person.dario", "not_home")

    # 3. Assert FCM high-priority incoming call arrives
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "alarmo_disarmed_away"
    assert fcm_msg.priority == "high"
    call_id = fcm_msg.call_id

    # 4. Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 5. User speaks affirmative intent to arm alarm
    await android_client.send_user_transcript("Inserisci l'allarme casa in modalità totale")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert "alarm_control_panel" in proposed["service"]
    assert proposed["requires_confirmation"] is True

    # 6. Verbal confirmation
    await android_client.send_user_transcript("Sì, confermo l'attivazione")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 7. Assert Home Assistant executed arm_away
    mock_ha.assert_service_called("alarm_control_panel", "arm_away")
    alarm_st = await mock_ha.get_state("alarm_control_panel.casa")
    assert alarm_st is not None
    assert alarm_st.state == "armed_away"

    # 8. Clean hang up
    await android_client.hang_up(reason="conversation_complete")
