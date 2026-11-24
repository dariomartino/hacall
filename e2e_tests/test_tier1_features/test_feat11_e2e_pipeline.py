"""Feature 11: Complete End-to-End Call Flow (T1-E2E) Test Cases."""
import pytest
import httpx
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_ai_controller import MockAIController
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter
from e2e_tests.helpers.audio_utils import generate_pcm_silence


@pytest.mark.tier1
async def test_full_lifecycle_event_trigger_fcm_ws_ai_confirm_service(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    mock_ai: MockAIController,
    android_client: MockAndroidClient,
):
    """
    E2E-T1-E2E-01: Full Lifecycle Pipeline:
    HA Event -> Trigger Engine -> FCM Push -> Android WS Connect -> AI Dialog -> Verbal Confirm -> HA Service.
    """
    # 1. Setup initial state
    await mock_ha.set_state("climate.gree_ac_sala_sala", "off")
    await mock_ha.set_state("person.dario", "home")

    # 2. Trigger event: Gree AC on while Dario is away
    await mock_ha.set_state("climate.gree_ac_sala_sala", "cool")
    await mock_ha.set_state("person.dario", "not_home")

    # 3. Assert FCM received incoming VoIP push
    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.call_id != ""
    assert fcm_msg.priority == "high"
    assert fcm_msg.rule_id == "gree_ac_away"
    call_id = fcm_msg.call_id

    # 4. Android app answers call: connects WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)

    # 5. Handshake: wait for call_ready
    ready_frame = await android_client.wait_for_frame("call_ready", timeout=5.0)
    assert ready_frame["call_id"] == call_id

    # 6. Audio config & streaming
    await android_client.send_audio_config(sample_rate=16000, chunk_size=1024)
    silence = generate_pcm_silence(duration_ms=100)
    await android_client.send_pcm_audio(silence)

    # 7. User voice utterance
    await android_client.send_user_transcript("Sì, spegni il clima per favore")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert "climate" in proposed["service"]
    assert proposed["requires_confirmation"] is True

    # 8. User verbal confirmation
    await android_client.send_user_transcript("Confermo, procedi.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["type"] == "action_executed"
    assert exec_frame["status"] == "success"

    # 9. Assert Home Assistant received service call
    mock_ha.assert_service_called("climate", "turn_off")

    # 10. Clean call termination
    await android_client.hang_up(reason="conversation_complete")


@pytest.mark.tier1
async def test_informational_call_flow_no_action(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """E2E-T1-E2E-02: Full Informational Call Flow Without Action Execution."""
    # Trigger laundry completed
    await mock_ha.set_state("input_select.fase_lavasciuga", "Finito")

    fcm_msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert fcm_msg.rule_id == "laundry_cycle_finished"
    assert fcm_msg.priority == "low"
    call_id = fcm_msg.call_id

    # Connect WebSocket
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # User acknowledges
    await android_client.send_user_transcript("Grazie, vado a stendere.")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert reply["sender"] == "assistant"

    # End call
    await android_client.hang_up(reason="user_hangup")


@pytest.mark.tier1
async def test_manual_outgoing_call_flow(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T1-E2E-03: Outgoing Manual Voice Call Flow."""
    call_id = "manual_call_001"
    await mock_ha.set_state("cover.serranda_sala_grande", "open")

    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id, manual=True)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Command: close cover
    await android_client.send_user_transcript("Chiudi la serranda della sala grande")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)
    await android_client.send_user_transcript("Sì")
    await android_client.wait_for_frame("action_executed", timeout=5.0)

    mock_ha.assert_service_called("cover", "close_cover", "cover.serranda_sala_grande")
    await android_client.hang_up()


@pytest.mark.tier1
async def test_verbal_decline_flow(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T1-E2E-04: User Decline Verbal Confirmation Flow."""
    call_id = "decline_call_002"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # AI proposes action
    await android_client.send_user_transcript("Inserisci l'allarme")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # User explicitly declines
    await android_client.send_user_transcript("No, lascia stare.")
    ack = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert "annullat" in ack["text"].lower()

    # Verify no alarm service executed
    for call in mock_ha.get_executed_services():
        assert call.get("domain") != "alarm_control_panel"
    await android_client.hang_up()


@pytest.mark.tier1
async def test_call_history_transcript_audit(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
    rest_client: httpx.AsyncClient,
):
    """E2E-T1-E2E-05: Call History and Full Transcript Audit Trail."""
    call_id = "audit_call_003"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.send_user_transcript("Test transcript logging")
    await android_client.wait_for_frame("transcription", timeout=5.0)
    await android_client.hang_up(reason="conversation_complete")

    # Fetch history via REST API
    resp = await rest_client.get("/api/history")
    assert resp.status_code == 200
    history = resp.json()
    assert len(history) >= 1
    found = [r for r in history if r["call_id"] == call_id]
    assert len(found) == 1
    record = found[0]
    assert record["status"] == "completed"
    assert len(record["transcripts"]) >= 1
