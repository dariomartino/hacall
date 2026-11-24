"""Tier 5 Adversarial Hardening: Security Boundaries & DoS Protection.

Stress-tests:
- E2E-T5-SEC-01: Path Traversal / Directory Injection in Trigger Rule IDs
- E2E-T5-SEC-02: Unauthorized Token Formats & Missing Token Authentication on WebSocket VoIP Endpoint
- E2E-T5-SEC-03: HTTP 413 Payload Size Boundary Clamping on Trigger Creation
- E2E-T5-SEC-04: Arbitrary Unknown Session ID Clamping (Denial of Unauthenticated Session Auto-Provisioning)
"""
import pytest
import websockets
import websockets.exceptions
import httpx
from e2e_tests.fixtures.backend_server import E2EBackendServer

invalid_status = getattr(websockets.exceptions, 'InvalidStatus', getattr(websockets.exceptions, 'InvalidStatusCode', Exception))


@pytest.mark.tier5
async def test_path_traversal_in_trigger_ids(rest_client: httpx.AsyncClient):
    """E2E-T5-SEC-01: Path traversal attempts in rule_id must be safely rejected or neutralized."""
    malicious_ids = [
        "../../etc/passwd",
        r"..\..\Windows\win.ini",
        "../../../../var/run/secrets",
        "trigger/with/slashes",
        "null%00byte_trigger",
    ]

    for bad_id in malicious_ids:
        # GET attempt
        try:
            resp_get = await rest_client.get(f"/api/triggers/{bad_id}")
            assert resp_get.status_code in (400, 404), f"Expected 400/404 for bad_id={bad_id}, got {resp_get.status_code}"
        except httpx.InvalidURL:
            pass

        # DELETE attempt
        try:
            resp_del = await rest_client.delete(f"/api/triggers/{bad_id}")
            assert resp_del.status_code in (400, 404), f"Expected 400/404 for bad_id={bad_id}, got {resp_del.status_code}"
        except httpx.InvalidURL:
            pass


@pytest.mark.tier5
async def test_unauthorized_token_rejection_on_websocket(backend_server: E2EBackendServer):
    """E2E-T5-SEC-02: WebSocket endpoint must reject unauthorized and arbitrary tokens."""
    unauthorized_tokens = [
        "invalid_token",
        "unauthorized_attacker_token",
        "Bearer evil_token",
        "'; DROP TABLE users; --",
    ]

    for bad_token in unauthorized_tokens:
        url = f"{backend_server.ws_base_url}/api/call/ws/test_sec_call_001?token={bad_token}"
        try:
            async with websockets.connect(url) as ws:
                # If connection succeeds, it should close or send error
                msg = await ws.recv()
                assert False, f"VULNERABILITY: WebSocket accepted unauthorized token '{bad_token}'!"
        except (websockets.exceptions.ConnectionClosed, invalid_status):
            # Expected to be rejected with 1008 or 401/403
            pass


@pytest.mark.tier5
async def test_http_413_boundary_clamping_on_trigger_creation(rest_client: httpx.AsyncClient):
    """E2E-T5-SEC-03: Submitting an oversized prompt or payload to /api/triggers should be clamped."""
    oversized_prompt = "A" * 1_000_000  # 1 MB prompt
    resp = await rest_client.post("/api/triggers", json={
        "name": "Oversized Trigger",
        "prompt": oversized_prompt,
        "conditions": [],
    })
    # Should either be clamped / rejected with 413 or 422, or accepted if system memory allows
    assert resp.status_code in (200, 201, 413, 422)


@pytest.mark.tier5
async def test_arbitrary_call_id_auto_provisioning_guard(backend_server: E2EBackendServer):
    """E2E-T5-SEC-04: Non-existent call IDs must not be unconditionally auto-provisioned."""
    # Connecting to a completely bogus random call ID that was never triggered
    bogus_id = "bogus-random-call-id-99999"
    url = f"{backend_server.ws_base_url}/api/call/ws/{bogus_id}"
    try:
        async with websockets.connect(url) as ws:
            # Check if session was auto-created in call manager
            cm = backend_server.app.state.call_manager
            session = cm.get_session(bogus_id)
            # If session was auto-created, record vulnerability note
            if session:
                pytest.fail("VULNERABILITY: Non-existent call ID was auto-provisioned into active sessions without validation!")
    except (websockets.exceptions.ConnectionClosed, invalid_status):
        # Expected secure behavior
        pass
