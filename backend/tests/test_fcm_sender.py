"""Unit tests for FCM Push Dispatcher and payload contracts."""

import pytest
from src.fcm_sender import FCMSender, MockFCMSender
from src.models import Priority


def test_token_registration_and_unregistration(mock_fcm_sender: MockFCMSender):
    assert mock_fcm_sender.register_token("tok_1") is True
    assert mock_fcm_sender.register_token("tok_2", "Pixel 8") is True
    assert mock_fcm_sender.register_token("") is False

    tokens = mock_fcm_sender.get_registered_tokens()
    assert len(tokens) == 2
    assert "tok_1" in tokens
    assert "tok_2" in tokens

    assert mock_fcm_sender.unregister_token("tok_1") is True
    assert mock_fcm_sender.unregister_token("non_existent") is False
    assert mock_fcm_sender.get_registered_tokens() == ["tok_2"]


@pytest.mark.asyncio
async def test_mock_fcm_push_payload_schema(mock_fcm_sender: MockFCMSender):
    mock_fcm_sender.register_token("device_abc")

    res = await mock_fcm_sender.send_incoming_call_push(
        call_id="call_uuid_123",
        rule_id="alarmo_away",
        title="Allarme Disarmato",
        prompt="Vuoi inserire l'antifurto?",
        priority=Priority.HIGH,
    )

    assert res["success"] is True
    assert res["call_id"] == "call_uuid_123"
    assert res["sent_count"] == 1

    last = mock_fcm_sender.last_push
    assert last is not None
    payload = last["payload"]

    # Verify high-priority VoIP data contracts (strictly string values)
    assert payload["type"] == "incoming_call"
    assert payload["call_id"] == "call_uuid_123"
    assert payload["rule_id"] == "alarmo_away"
    assert payload["title"] == "Allarme Disarmato"
    assert payload["prompt"] == "Vuoi inserire l'antifurto?"
    assert payload["priority"] == "high"
    assert isinstance(payload["timestamp"], str)
    assert int(payload["timestamp"]) > 0


@pytest.mark.asyncio
async def test_targeted_push_single_token(mock_fcm_sender: MockFCMSender):
    mock_fcm_sender.register_token("tok_a")
    mock_fcm_sender.register_token("tok_b")

    res = await mock_fcm_sender.send_incoming_call_push(
        call_id="call_uuid_456",
        rule_id="r1",
        title="Test",
        prompt="Test prompt",
        token="tok_b",
    )

    assert res["sent_count"] == 1
    assert mock_fcm_sender.last_push["targets"] == ["tok_b"]


@pytest.mark.asyncio
async def test_uninitialized_production_fcm_graceful():
    sender = FCMSender()
    res = await sender.send_incoming_call_push(
        call_id="cid",
        rule_id="r1",
        title="T",
        prompt="P",
    )
    assert res["success"] is False
    assert "not initialized" in res["error"]
