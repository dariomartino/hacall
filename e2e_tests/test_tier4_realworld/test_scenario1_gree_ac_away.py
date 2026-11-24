"""Tier 4: Scenario 1 - Gree AC Left Running When Away.

Exercises:
- E2E-T4-SCN-01: Full user journey for Gree AC multi-split left on while Dario leaves home.
"""
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario1_gree_ac_away(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    Scenario 1: Dario leaves home leaving Gree AC in Sala on at 24°C.
    Verifies full flow: Trigger -> High-Priority VoIP Push -> Answer Call ->
    AI Proposes Turn Off -> Affirmative Verbal Confirmation -> Service Executed -> AC Off.
    """
    # 1. Preconditions: Dario is home, Gree AC in Sala is cooling at 24°C
    await mock_ha.set_state("climate.gree_ac_sala_sala", "cool", {"temperature": 24.0})
    await mock_ha.set_state("person.dario", "home")

    # 2. Stimulus: Dario departs from home
    await mock_ha.set_state("person.dario", "not_home")

    # 3. Assert FCM high-priority incoming call arrives
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "gree_ac_away"
    assert fcm_msg.priority == "high"
    assert fcm_msg.call_id != ""
    call_id = fcm_msg.call_id

    # 4. Android app answers call: WebSocket handshake
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    ready = await android_client.wait_for_frame("call_ready", timeout=5.0)
    assert ready["call_id"] == call_id

    # 5. Audio exchange & user voice command
    await android_client.send_pcm_audio(b"\x00\x00" * 512)
    await android_client.send_user_transcript("Sì, spegni il clima della sala")

    # 6. Action proposal: requires verbal confirmation
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert "climate" in proposed["service"]
    assert proposed["requires_confirmation"] is True

    # 7. Verbal affirmative confirmation
    await android_client.send_user_transcript("Confermo, spegnilo subito.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 8. Assert Home Assistant executed service call and updated state
    mock_ha.assert_service_called("climate", "turn_off")
    final_state = await mock_ha.get_state("climate.gree_ac_sala_sala")
    assert final_state is not None
    assert final_state.state == "off"

    # 9. Clean termination
    await android_client.hang_up(reason="conversation_complete")
