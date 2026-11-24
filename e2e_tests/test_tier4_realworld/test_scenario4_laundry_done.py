"""Tier 4: Scenario 4 - Washing Machine Cycle Completion Reminder.

Exercises:
- E2E-T4-SCN-04: Purely informational call flow without action execution.
"""
import pytest
import httpx

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier4
async def test_scenario4_laundry_done(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
    rest_client: httpx.AsyncClient,
):
    """
    Scenario 4: Washing machine cycle completes.
    Verifies: Low priority notification -> User answers -> AI delivers spoken reminder ->
    User thanks assistant -> Call terminates cleanly with 0 actions executed.
    """
    # 1. Preconditions
    await mock_ha.set_state("input_select.fase_lavasciuga", "In lavaggio")

    # 2. Stimulus: cycle finishes
    await mock_ha.set_state("input_select.fase_lavasciuga", "Finito")

    # 3. Low priority FCM push received
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "laundry_cycle_finished"
    assert fcm_msg.priority == "low"
    call_id = fcm_msg.call_id

    # 4. Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 5. User acknowledges reminder
    await android_client.send_user_transcript("Grazie mille, vado subito a stendere")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert reply["sender"] == "assistant"

    # 6. Call ends
    await android_client.hang_up(reason="conversation_complete")

    # 7. Assert ZERO Home Assistant services were invoked
    assert len(mock_ha.get_executed_services()) == 0

    # 8. Assert call history persists completed record with 0 actions
    hist_resp = await rest_client.get("/api/history")
    assert hist_resp.status_code == 200
    records = [r for r in hist_resp.json() if r.get("call_id") == call_id]
    assert len(records) >= 1
    assert len(records[0]["actions_executed"]) == 0
