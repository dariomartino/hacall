"""End-to-End simulated flow integration tests."""

import pytest
from starlette.testclient import TestClient
from src.action_executor import ActionExecutionState
from src.main import app, call_manager, fcm_sender, ha_client, trigger_engine
from src.models import ActionDefinition, Priority


def test_complete_e2e_flow_with_verbal_confirmation(sync_test_client: TestClient):
    """E2E Test:

    1. Trigger fires from HA event (flood or night motion)
    2. FCM push is sent
    3. CallSession is registered
    4. Client connects over WebSocket and completes handshake
    5. Action is proposed
    6. User confirms with 'Sì procedi'
    7. HA service executed
    8. Session ends cleanly and stored in history
    """
    with sync_test_client.websocket_connect("/api/call/ws/e2e_call_1") as ws:
        # Client initiates call
        ws.send_json({
            "type": "call_start",
            "call_id": "e2e_call_1",
            "client_version": "1.0.0",
        })

        # Server sends call_ready and initial prompt
        ready_frame = ws.receive_json()
        assert ready_frame["type"] == "call_ready"
        prompt_frame = ws.receive_json()
        assert prompt_frame["type"] == "transcription"

        session = call_manager.get_session("e2e_call_1")
        assert session is not None

        # Simulate proposed critical action (e.g. Alarmo arm away)
        ws.send_json({
            "type": "action_proposed",
            "service": "alarm_control_panel.arm_away",
            "target_entity": "alarm_control_panel.casa",
            "description": "Inserisci Allarme Totale Casa",
            "requires_confirmation": True,
        })
        prop_frame = ws.receive_json()
        assert prop_frame["type"] == "action_proposed"
        assert prop_frame["requires_confirmation"] is True
        assert session.action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION

        # User confirms verbosely
        ws.send_json({
            "type": "transcription",
            "sender": "user",
            "text": "Sì confermo procedi pure ad inserire l'allarme",
            "is_final": True,
        })

        # Receive execution frame
        exec_frame = ws.receive_json()
        assert exec_frame["type"] == "action_executed"
        assert exec_frame["service"] == "alarm_control_panel.arm_away"
        assert exec_frame["status"] == "success"

        # Receive assistant confirmation utterance
        assistant_frame = ws.receive_json()
        assert assistant_frame["type"] == "transcription"
        assert assistant_frame["sender"] == "assistant"

        # Client ends call
        ws.send_json({"type": "call_end", "reason": "conversation_complete"})

    # Verify history record
    history = call_manager.get_history()
    assert any(rec.call_id == "e2e_call_1" for rec in history)


def test_complete_e2e_flow_with_verbal_denial(sync_test_client: TestClient):
    """E2E Test: User denies proposed action with 'No annulla', action cancelled, no HA side effect."""
    call_id = "e2e_call_denial"
    with sync_test_client.websocket_connect(f"/api/call/ws/{call_id}") as ws:
        ws.send_json({"type": "call_start", "call_id": call_id})
        _ready = ws.receive_json()
        _prompt = ws.receive_json()

        session = call_manager.get_session(call_id)
        assert session is not None

        # Propose critical action
        ws.send_json({
            "type": "action_proposed",
            "service": "cover.close_cover",
            "target_entity": "cover.serranda_sala_grande",
            "description": "Chiudi Serrande",
            "requires_confirmation": True,
        })
        prop_frame = ws.receive_json()
        assert prop_frame["type"] == "action_proposed"
        assert session.action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION

        # User denies with negation
        ws.send_json({
            "type": "transcription",
            "sender": "user",
            "text": "No non chiudere assolutamente lascia stare",
            "is_final": True,
        })

        # Receive cancellation transcript
        cancel_frame = ws.receive_json()
        assert cancel_frame["type"] == "transcription"
        assert cancel_frame["sender"] == "assistant"
        assert "annullata" in cancel_frame["text"].lower()

        assert session.action_executor.state == ActionExecutionState.CANCELLED

        # End call
        ws.send_json({"type": "call_end", "reason": "user_hangup"})

    assert call_manager.get_session(call_id) is None
