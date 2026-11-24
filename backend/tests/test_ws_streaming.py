"""Unit and integration tests for full-duplex WebSocket audio streaming & control frames."""

import time
import pytest
from starlette.testclient import TestClient
from src.action_executor import ActionExecutionState
from src.main import app, call_manager
from src.models import ActionDefinition


def test_ws_connection_handshake(sync_test_client: TestClient):
    """Test WebSocket handshake: client sends call_start, server replies call_ready."""
    with sync_test_client.websocket_connect("/api/call/ws/test_ws_1") as ws:
        ws.send_json({
            "type": "call_start",
            "call_id": "test_ws_1",
            "client_version": "1.0.0",
            "timestamp": int(time.time() * 1000),
        })

        resp = ws.receive_json()
        assert resp["type"] == "call_ready"
        assert resp["call_id"] == "test_ws_1"
        assert "session_id" in resp

        # Client receives initial prompt transcription
        prompt_frame = ws.receive_json()
        assert prompt_frame["type"] == "transcription"
        assert prompt_frame["sender"] == "assistant"
        assert len(prompt_frame["text"]) > 0


def test_ws_audio_config_frame(sync_test_client: TestClient):
    """Test audio_config control frame exchange."""
    with sync_test_client.websocket_connect("/api/call/ws/test_ws_2") as ws:
        ws.send_json({
            "type": "audio_config",
            "encoding": "pcm_s16le",
            "sample_rate": 16000,
            "channels": 1,
            "chunk_size": 1024,
        })
        # Audio config frame is received without error


def test_ws_binary_pcm_streaming(sync_test_client: TestClient):
    """Test streaming 1024-byte PCM audio chunks to WebSocket."""
    with sync_test_client.websocket_connect("/api/call/ws/test_ws_3") as ws:
        pcm_chunk = b"\x00" * 1024
        ws.send_bytes(pcm_chunk)
        # Server accepts chunk into AudioHandler without exception


def test_ws_transcription_action_confirmation_flow(sync_test_client: TestClient):
    """Test full cycle: propose critical action -> user sends affirmative transcript -> action executed."""
    call_id = "test_ws_confirm"
    with sync_test_client.websocket_connect(f"/api/call/ws/{call_id}") as ws:
        ws.send_json({"type": "call_start", "call_id": call_id})
        _ready = ws.receive_json()
        _prompt = ws.receive_json()

        session = call_manager.get_session(call_id)
        assert session is not None

        # Propose critical action over WebSocket control frame
        ws.send_json({
            "type": "action_proposed",
            "service": "climate.turn_off",
            "target_entity": "climate.gree_ac_sala_sala",
            "description": "Spegni Climatizzatore Sala",
            "requires_confirmation": True,
        })
        prop_frame = ws.receive_json()
        assert prop_frame["type"] == "action_proposed"
        assert prop_frame["service"] == "climate.turn_off"
        assert prop_frame["requires_confirmation"] is True
        assert session.action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION

        # User sends affirmative verbal confirmation transcript
        ws.send_json({
            "type": "transcription",
            "sender": "user",
            "text": "Sì confermo spegni pure",
            "is_final": True,
        })

        # Expect action_executed frame
        exec_frame = ws.receive_json()
        assert exec_frame["type"] == "action_executed"
        assert exec_frame["service"] == "climate.turn_off"
        assert exec_frame["status"] == "success"

        # Expect assistant confirmation message transcript
        confirm_transcript = ws.receive_json()
        assert confirm_transcript["type"] == "transcription"
        assert confirm_transcript["sender"] == "assistant"
        assert "eseguito" in confirm_transcript["text"].lower()


def test_ws_call_end(sync_test_client: TestClient):
    """Test call_end control frame ends session cleanly and records in history."""
    call_id = "test_ws_end"
    with sync_test_client.websocket_connect(f"/api/call/ws/{call_id}") as ws:
        ws.send_json({"type": "call_start", "call_id": call_id})
        _ready = ws.receive_json()
        _prompt = ws.receive_json()

        # Send call_end
        ws.send_json({
            "type": "call_end",
            "reason": "user_hangup",
        })

    # Session should now be in history
    assert call_manager.get_session(call_id) is None
    history = call_manager.get_history()
    assert any(rec.call_id == call_id for rec in history)
