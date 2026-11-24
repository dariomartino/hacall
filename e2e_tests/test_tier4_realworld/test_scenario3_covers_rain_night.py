"""Tier 4: Scenario 3 - Shutters Open During Rain or Night.

Exercises:
- E2E-T4-SCN-03: Multi-shutter closure when night or rain is detected.
"""
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario3_covers_rain_night(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """
    Scenario 3: Nightfall triggers closure of open shutters.
    Verifies: Nightfall Trigger -> Medium FCM Push -> Connect ->
    AI Proposes Cover Close -> Confirmation -> Covers Closed.
    """
    # 1. Preconditions: covers are open, sun is above horizon
    await mock_ha.set_state("cover.serranda_sala_grande", "open")
    await mock_ha.set_state("sun.sun", "above_horizon")

    # 2. Stimulus: sun sets below horizon
    await mock_ha.set_state("sun.sun", "below_horizon")

    # 3. Assert FCM incoming call received
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "covers_open_rain_or_night"
    assert fcm_msg.priority == "medium"
    call_id = fcm_msg.call_id

    # 4. Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 5. User speaks to close shutters
    await android_client.send_user_transcript("Chiudi la serranda della sala grande")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert "cover" in proposed["service"]

    # 6. User confirms
    await android_client.send_user_transcript("Sì, procedi.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 7. Assert Home Assistant executed close_cover
    mock_ha.assert_service_called("cover", "close_cover")
    cover_st = await mock_ha.get_state("cover.serranda_sala_grande")
    assert cover_st is not None
    assert cover_st.state == "closed"

    # 8. Clean termination
    await android_client.hang_up(reason="conversation_complete")
