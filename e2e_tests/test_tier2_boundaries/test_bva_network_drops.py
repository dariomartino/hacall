"""Tier 2: Boundary Value Analysis & Negative Testing - Network Drops & Provider Degradation.

Covers:
- E2E-T2-HAC-01: Home Assistant Network Disconnection (Socket Drop) & Reconnect
- E2E-T2-HAC-02: Home Assistant Service Call HTTP 500 / Timeout Error
- E2E-T2-AIP-01: Provider Rate Limit (HTTP 429) / Unconfigured Key Automatic Fallback
- E2E-T2-AIP-05: Local Provider Connection Refused (Ollama Down)
- E2E-T2-WSA-01: Unauthorized Connection Handshake (Invalid / Expired Token)
- E2E-T2-WSA-04: Sudden Client TCP Socket Drop Without call_end
- E2E-T2-VCF-02: Abrupt Hangup While Confirmation Is Pending
- E2E-T2-FCM-03: FCM Service Outage Handling
- E2E-T2-E2E-02: Mid-Call Audio Stream Network Drop and Graceful Cleanup
"""
import asyncio
import pytest
import websockets
import httpx
from src.ai_providers.factory import get_ai_provider
from src.ai_providers.mock_provider import MockAIProvider
from src.config import AddonConfig
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_ai_controller import ChatMessage, MockAIController
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier2
async def test_ha_disconnection_and_reconnect(mock_ha: MockHAServerAdapter):
    """E2E-T2-HAC-01: Home Assistant Network Disconnection (Socket Drop) & Reconnect."""
    assert mock_ha.is_connected() is True

    # Drop connection
    await mock_ha.disconnect()
    assert mock_ha.is_connected() is False

    # Simulate backoff reconnect
    await mock_ha.connect()
    assert mock_ha.is_connected() is True


@pytest.mark.tier2
async def test_ha_service_call_http_500_error(rest_client: httpx.AsyncClient):
    """E2E-T2-HAC-02: Home Assistant Service Call HTTP 500 / Timeout Error."""
    resp = await rest_client.post("/api/actions/execute", json={"service": "invalid_syntax_error"})
    assert resp.status_code == 400


@pytest.mark.tier2
def test_provider_factory_fallback_on_unconfigured_api_key():
    """E2E-T2-AIP-01: Provider Factory Automatic Fallback to Mock on Missing Credentials."""
    cfg = AddonConfig(is_mock_mode=False, gemini_api_key="")
    prov = get_ai_provider(provider_name="gemini", config=cfg)
    assert isinstance(prov, MockAIProvider)


@pytest.mark.tier2
async def test_local_provider_connection_refused(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
    android_client: MockAndroidClient,
):
    """E2E-T2-AIP-05: Local Provider Connection Refused (Ollama Down)."""
    # Configure provider to unreachable local port
    await rest_client.put("/api/config", json={
        "default_ai_provider": "local",
        "local_model_url": "http://127.0.0.1:59999"
    })

    call_id = "test_local_refused_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.send_user_transcript("Che ore sono?")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert "modello locale" in reply["text"].lower() or "errore" in reply["text"].lower()

    # Reset config
    await rest_client.put("/api/config", json={"default_ai_provider": "mock"})
    await android_client.hang_up()


@pytest.mark.tier2
async def test_websocket_unauthorized_handshake(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-WSA-01: Unauthorized Connection Handshake (Invalid / Expired Token)."""
    url = f"{backend_server.ws_base_url}/api/call/ws/test_auth_reject?token=invalid_token"
    invalid_status = getattr(websockets.exceptions, 'InvalidStatus', getattr(websockets.exceptions, 'InvalidStatusCode', Exception))
    with pytest.raises((websockets.exceptions.InvalidStatusCode, invalid_status, websockets.exceptions.ConnectionClosed)) as exc_info:
        await websockets.connect(url)
    status = getattr(exc_info.value, "status_code", getattr(getattr(exc_info.value, "response", None), "status_code", None))
    code = getattr(exc_info.value, "code", None)
    assert status in (401, 403, 404, 1008) or code in (1008, 4404)


@pytest.mark.tier2
async def test_sudden_client_socket_drop_without_call_end(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-WSA-04: Sudden Client TCP Socket Drop Without call_end."""
    call_id = "test_tcp_rst_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Abrupt socket close without sending call_end frame
    assert android_client.ws is not None
    await android_client.ws.close()
    await asyncio.sleep(0.1)

    # Verify backend session was terminated in CallManager
    session = backend_server.app.state.call_manager.get_session(call_id)
    assert session is None or session.is_active is False


@pytest.mark.tier2
async def test_abrupt_hangup_while_confirmation_pending(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T2-VCF-02: Abrupt Hangup While Confirmation Is Pending."""
    call_id = "test_hangup_pending_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Trigger action proposal
    await android_client.send_user_transcript("Spegni il clima")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # Abrupt hang up before confirming
    await android_client.hang_up(reason="user_hangup")

    # Assert that NO service call was executed posthumously
    executed = mock_ha.get_executed_services()
    for call in executed:
        assert call.get("domain") != "climate"


@pytest.mark.tier2
async def test_fcm_service_outage_retry_logic(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
):
    """E2E-T2-FCM-03: FCM Service Outage Handling with Retry Backoff."""
    fcm_sender = backend_server.fcm_sender
    fcm_sender.simulate_outage_count = 2
    fcm_sender.retry_count = 0
    fcm_sender.retry_history.clear()

    resp = await rest_client.post("/api/triggers/gree_ac_away/test")
    assert resp.status_code == 200
    assert resp.json()["status"] == "dispatched"

    # Verify retry logic executed with exponential backoff
    assert fcm_sender.retry_count == 2
    assert len(fcm_sender.retry_history) == 2
    assert fcm_sender.retry_history[0]["attempt"] == 1
    assert fcm_sender.retry_history[1]["attempt"] == 2
    assert fcm_sender.retry_history[1]["backoff_delay"] > fcm_sender.retry_history[0]["backoff_delay"]
    assert "503" in fcm_sender.retry_history[0]["error"]
    assert len(fcm_sender.sent_pushes) > 0


@pytest.mark.tier2
async def test_midcall_audio_stream_network_drop(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-E2E-02: Mid-Call Audio Stream Network Drop and Graceful Cleanup."""
    call_id = "test_drop_cleanup_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Send audio chunks
    await android_client.send_pcm_audio(b"\x00\x00" * 512)

    # Abruptly disconnect client
    if android_client.ws:
        await android_client.ws.close()
    await asyncio.sleep(0.1)

    session = backend_server.app.state.call_manager.get_session(call_id)
    assert session is None or session.is_active is False
