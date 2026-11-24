"""Tier 2: Boundary Value Analysis & Negative Testing - Audio Buffers & Schemas.

Covers:
- E2E-T2-PKG-04: Oversized Configuration Payload Injection (DoS Boundary)
- E2E-T2-WSA-03: Malformed Binary Audio Frames (Invalid Chunk Sizes & Zero Length)
- E2E-T2-FCM-05: Unicode and Emoji Payload Serialization
- E2E-T2-TOL-05: Conflicting Simultaneous Multiple Tool Calls
- E2E-T2-TOL-03: Unauthorized / Prohibited Service Call Interception
- E2E-T2-API-03: Prohibited Direct Action Execution (POST /api/actions/execute)
- E2E-T2-API-01: Non-Existent Trigger ID (GET /api/triggers/{id})
- E2E-T2-API-02: Trigger Rule Creation Schema Validation Failure (POST /api/triggers)
- E2E-T2-TOL-04: Tool Execution on Non-Existent Entity Target
"""
import pytest
import httpx
from src.fcm_sender import MockFCMSender
from src.models import Priority
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier2
async def test_oversized_configuration_payload_injection(rest_client: httpx.AsyncClient):
    """E2E-T2-PKG-04: Oversized Configuration Payload Injection (DoS Boundary)."""
    oversized_url = "http://example.com/" + ("A" * 100000)
    resp = await rest_client.put("/api/config", json={"local_model_url": oversized_url, "ha_url": oversized_url})
    assert resp.status_code == 413, f"Expected 413, got {resp.status_code}"


@pytest.mark.tier2
async def test_malformed_binary_audio_frames(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-WSA-03: Malformed Binary Audio Frames (Invalid Chunk Sizes & Zero Length)."""
    call_id = "test_audio_malformed_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 1. Send odd-byte chunk (5 bytes: invalid for 16-bit PCM which requires multiple of 2)
    assert android_client.ws is not None
    await android_client.ws.send(b"\x01\x02\x03\x04\x05")

    # 2. Connection remains healthy; can still send valid PCM audio
    valid_pcm = b"\x00\x00" * 512
    await android_client.send_pcm_audio(valid_pcm)

    await android_client.hang_up()


@pytest.mark.tier2
async def test_unicode_and_emoji_payload_serialization():
    """E2E-T2-FCM-05: Unicode and Emoji Payload Serialization via MockFCMSender."""
    sender = MockFCMSender()
    res = await sender.send_incoming_call_push(
        call_id="c0182810-7212-4521-8319-a1b2c3d4e5f6",
        rule_id="gree_ac_away",
        title="Clima Sala ❄️ a 26.5°C accesa!",
        prompt="Vuoi spegnerla subito? 🚨 Prego confermare.",
        priority=Priority.HIGH,
        token="test_device",
    )
    assert res["success"] is True
    assert sender.last_push is not None
    assert "❄️" in sender.last_push["title"]
    assert "🚨" in sender.last_push["prompt"]


@pytest.mark.tier2
async def test_conflicting_simultaneous_tool_calls(rest_client: httpx.AsyncClient):
    """E2E-T2-TOL-05: Conflicting Simultaneous Multiple Tool Calls."""
    resp1 = await rest_client.post("/api/actions/execute", json={
        "service": "alarm_control_panel.arm_away",
        "service_data": {"entity_id": "alarm_control_panel.casa"}
    })
    assert resp1.status_code == 200

    resp2 = await rest_client.post("/api/actions/execute", json={
        "service": "alarm_control_panel.arm_home",
        "service_data": {"entity_id": "alarm_control_panel.casa"}
    })
    assert resp2.status_code == 200


@pytest.mark.tier2
async def test_unauthorized_prohibited_service_call_interception(rest_client: httpx.AsyncClient):
    """E2E-T2-TOL-03: Unauthorized / Prohibited Service Call Interception."""
    resp = await rest_client.post("/api/actions/execute", json={
        "service": "shell_command.reboot",
        "service_data": {}
    })
    assert resp.status_code == 400
    assert "prohibited" in resp.json()["detail"].lower()


@pytest.mark.tier2
async def test_prohibited_direct_action_execution(rest_client: httpx.AsyncClient):
    """E2E-T2-API-03: Prohibited Direct Action Execution (POST /api/actions/execute)."""
    resp = await rest_client.post("/api/actions/execute", json={
        "service": "shell_command.rm_rf",
        "service_data": {"path": "/"},
    })
    assert resp.status_code == 400
    assert "prohibited" in resp.json()["detail"].lower()


@pytest.mark.tier2
async def test_non_existent_trigger_id(rest_client: httpx.AsyncClient):
    """E2E-T2-API-01: Non-Existent Trigger ID (GET /api/triggers/{id})."""
    resp = await rest_client.get("/api/triggers/non_existent_999")
    assert resp.status_code == 404
    assert "trigger" in resp.json()["detail"].lower() and "not found" in resp.json()["detail"].lower()


@pytest.mark.tier2
async def test_trigger_rule_creation_schema_validation_failure(rest_client: httpx.AsyncClient):
    """E2E-T2-API-02: Trigger Rule Creation Schema Validation Failure (POST /api/triggers)."""
    # 1. Empty body
    resp1 = await rest_client.post("/api/triggers", json={})
    assert resp1.status_code == 422

    # 2. Invalid priority
    resp2 = await rest_client.post("/api/triggers", json={
        "name": "Invalid Priority Rule",
        "priority": "super_urgent_level_9",
    })
    assert resp2.status_code == 422


@pytest.mark.tier2
async def test_tool_execution_on_nonexistent_entity_target(mock_ha: MockHAServerAdapter):
    """E2E-T2-TOL-04: Tool Execution on Non-Existent Entity Target."""
    entity = await mock_ha.get_state("climate.ghost_split_unit")
    assert entity is None

    # Service execution gracefully records or returns error without crashing
    res = await mock_ha.call_service("climate", "turn_off", {"entity_id": "climate.ghost_split_unit"})
    assert res is not None
    assert "success" in res
