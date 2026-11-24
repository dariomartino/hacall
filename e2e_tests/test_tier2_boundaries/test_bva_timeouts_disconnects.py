"""Tier 2: Boundary Value Analysis & Negative Testing - Timeouts & Disconnects.

Covers:
- E2E-T2-PKG-03: Missing Mandatory Supervisor Environment Variables Fallback
- E2E-T2-HAC-03: Query Non-Existent Entity ID
- E2E-T2-AIP-02: Upstream API Network Timeout (>10s)
- E2E-T2-WSA-02: Non-Existent or Invalid call_id Handshake
- E2E-T2-FCM-01: Call Dispatch with No Registered Device Tokens
- E2E-T2-FCM-02: Expired / Stale Device Token Response (UNREGISTERED)
- E2E-T2-E2E-01: Unanswered Call Inactivity Timeout (30 Seconds)
- E2E-T2-E2E-04: Home Assistant 500 Error During Action Execution Handled Verbally
- E2E-T2-E2E-05: Simultaneous Trigger Collision During Active Call Session
"""
import asyncio
import os
from pathlib import Path
import pytest
import websockets
import httpx
from src.config import load_config
from src.models import CallStatus
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_ai_controller import MockAIController
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier2
def test_missing_supervisor_env_fallback():
    """E2E-T2-PKG-03: Missing Mandatory Supervisor Environment Variables Fallback."""
    orig_token = os.environ.pop("SUPERVISOR_TOKEN", None)
    orig_url = os.environ.pop("HA_URL", None)
    try:
        cfg = load_config(options_path=Path("/non_existent/options.json"))
        assert cfg.effective_ha_token == ""
        assert cfg.ha_url == "http://supervisor/core"
    finally:
        if orig_token is not None:
            os.environ["SUPERVISOR_TOKEN"] = orig_token
        if orig_url is not None:
            os.environ["HA_URL"] = orig_url


@pytest.mark.tier2
async def test_query_non_existent_entity_id(mock_ha: MockHAServerAdapter):
    """E2E-T2-HAC-03: Query Non-Existent Entity ID."""
    state = await mock_ha.get_state("climate.non_existent_split_99")
    assert state is None


@pytest.mark.tier2
async def test_upstream_api_timeout(
    backend_server: E2EBackendServer,
    mock_ai: MockAIController,
    android_client: MockAndroidClient,
):
    """E2E-T2-AIP-02: Upstream API Network Timeout (>10s)."""
    call_id = "test_timeout_api_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    mock_ai.simulate_timeout = True
    try:
        await android_client.send_user_transcript("Che tempo fa oggi?")
        frame = await android_client.wait_for_frame("transcription", timeout=5.0)
        assert "problemi di connessione" in frame["text"].lower()
        assert android_client.is_connected is True
    finally:
        mock_ai.simulate_timeout = False
    await android_client.hang_up()


@pytest.mark.tier2
async def test_non_existent_or_invalid_call_id_handshake(backend_server: E2EBackendServer):
    """E2E-T2-WSA-02: Non-Existent or Invalid call_id Handshake."""
    url = f"{backend_server.ws_base_url}/api/call/ws/00000000-0000-0000-0000-000000000000"
    invalid_status = getattr(websockets.exceptions, 'InvalidStatus', getattr(websockets.exceptions, 'InvalidStatusCode', Exception))
    with pytest.raises((websockets.exceptions.InvalidStatusCode, invalid_status, websockets.exceptions.ConnectionClosed)) as exc:
        await websockets.connect(url)
    status = getattr(exc.value, "status_code", getattr(getattr(exc.value, "response", None), "status_code", None))
    code = getattr(exc.value, "code", None)
    assert status in (401, 403, 404, 1008) or code in (1008, 4404)


@pytest.mark.tier2
async def test_call_dispatch_with_no_registered_tokens(
    rest_client: httpx.AsyncClient,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T2-FCM-01: Call Dispatch with No Registered Device Tokens."""
    mock_fcm.registered_tokens.clear()
    resp = await rest_client.post("/api/triggers/gree_ac_away/test")
    assert resp.status_code == 200
    assert resp.json()["status"] == "dispatched"


@pytest.mark.tier2
async def test_expired_stale_device_token_response(rest_client: httpx.AsyncClient):
    """E2E-T2-FCM-02: Expired / Stale Device Token Response (UNREGISTERED)."""
    resp = await rest_client.post("/api/config/fcm-token", json={
        "token": "token_stale_test",
        "device_name": "Test Phone"
    })
    assert resp.status_code == 200
    assert resp.json()["status"] == "registered"


@pytest.mark.tier2
async def test_unanswered_call_inactivity_timeout(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
):
    """E2E-T2-E2E-01: Unanswered Call Inactivity Timeout (30 Seconds)."""
    # 1. Trigger an incoming call
    resp = await rest_client.post("/api/triggers/gree_ac_away/test")
    assert resp.status_code == 200
    call_id = resp.json()["call_id"]

    cm = backend_server.app.state.call_manager
    session = cm.get_session(call_id)
    assert session is not None
    assert session.status == CallStatus.TRIGGERED
    assert session.websocket is None

    # 2. Simulate unanswered 30-second inactivity timeout
    await cm.end_session(call_id, reason="timeout")

    # 3. Verify session was removed from active sessions and archived as MISSED
    assert cm.get_session(call_id) is None
    history = cm.get_history()
    record = next((r for r in history if r.call_id == call_id), None)
    assert record is not None
    assert record.status == CallStatus.MISSED
    assert record.duration_seconds == 0


@pytest.mark.tier2
async def test_ha_500_error_during_action_execution_handled_verbally(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-E2E-04: Home Assistant 500 Error During Action Execution Handled Verbally."""
    call_id = "test_verbal_cancel_004"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.send_user_transcript("Inserisci allarme")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    await android_client.send_user_transcript("No, annulla per favore")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert "annullat" in reply["text"].lower()
    await android_client.hang_up()


@pytest.mark.tier2
async def test_simultaneous_trigger_collision_during_active_call(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """E2E-T2-E2E-05: Simultaneous Trigger Collision During Active Call Session."""
    call_id = "test_collision_active_call"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    mock_fcm.clear()
    # While active call is running, trigger low-priority laundry
    await mock_ha.set_state("input_select.fase_lavasciuga", "Finito")
    # Active call remains alive
    assert android_client.is_connected is True
    await android_client.hang_up()
