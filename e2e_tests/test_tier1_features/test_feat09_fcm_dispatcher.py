"""Feature 9: FCM Push Dispatcher (T1-FCM) Test Cases."""
import pytest
import httpx
from src.fcm_sender import FCMSenderBase, MockFCMSender
from src.models import Priority
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.helpers.assertions import assert_valid_uuid


@pytest.mark.tier1
async def test_fcm_payload_serialization():
    """E2E-T1-FCM-01: High-Priority VoIP Push Payload Serialization via MockFCMSender."""
    sender = MockFCMSender()
    assert isinstance(sender, FCMSenderBase)

    res = await sender.send_incoming_call_push(
        call_id="c0182810-7212-4521-8319-a1b2c3d4e5f6",
        rule_id="gree_ac_away",
        title="Clima Acceso",
        prompt="Il clima è rimasto acceso. Vuoi spegnerlo?",
        priority=Priority.HIGH,
        token="device_token_abc",
    )
    assert res["success"] is True
    assert sender.last_push is not None
    payload = sender.last_push

    assert payload["type"] == "incoming_call"
    assert_valid_uuid(payload["call_id"], "call_id")
    assert payload["rule_id"] == "gree_ac_away"
    assert payload["priority"] == "high"
    assert "timestamp" in payload
    # Ensure all values in FCM data payload are strings
    for k, v in payload.items():
        assert isinstance(v, str), f"FCM data key '{k}' must be string, got {type(v)}"


@pytest.mark.tier1
async def test_fcm_device_token_registration(rest_client: httpx.AsyncClient):
    """E2E-T1-FCM-02: Device Token Registration via REST API."""
    token_payload = {"token": "fcm_test_token_pixel8", "device_name": "Pixel 8 Pro"}
    resp = await rest_client.post("/api/config/fcm-token", json=token_payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "registered"
    assert data["token"] == "fcm_test_token_pixel8"


@pytest.mark.tier1
async def test_fcm_priority_enumeration_mapping():
    """E2E-T1-FCM-03: Priority Mapping Verification in FCMSender."""
    sender = MockFCMSender()
    for p in [Priority.CRITICAL, Priority.HIGH, Priority.MEDIUM, Priority.LOW]:
        await sender.send_incoming_call_push(
            call_id="c0182810-7212-4521-8319-a1b2c3d4e5f6",
            rule_id=f"rule_{p.value}",
            title=f"Rule {p.value}",
            prompt="Prompt",
            priority=p,
            token="tok",
        )
        assert sender.last_push["priority"] == p.value


@pytest.mark.tier1
async def test_fcm_test_push_trigger_dispatch(
    rest_client: httpx.AsyncClient,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-FCM-04: Test Push REST Trigger Dispatch."""
    mock_fcm.clear()
    resp = await rest_client.post("/api/triggers/gree_ac_away/test")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "dispatched"
    assert "call_id" in data

    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "gree_ac_away"
    assert msg.call_id == data["call_id"]


@pytest.mark.tier1
async def test_fcm_multi_device_broadcast():
    """E2E-T1-FCM-05: Multi-Device FCM Broadcast Support."""
    sender = MockFCMSender()
    devices = ["token_phone_dario", "token_tablet_dario", "token_auto_dario"]
    for d in devices:
        assert sender.register_token(d) is True

    assert len(sender.get_registered_tokens()) == 3
    for d in devices:
        assert d in sender.get_registered_tokens()

    res = await sender.send_incoming_call_push(
        call_id="c0182810-7212-4521-8319-a1b2c3d4e5f6",
        rule_id="gree_ac_away",
        title="Clima",
        prompt="Prompt",
    )
    assert res["success"] is True
    assert res["sent_count"] == 3
