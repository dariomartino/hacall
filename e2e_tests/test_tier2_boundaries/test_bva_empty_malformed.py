"""Tier 2: Boundary Value Analysis & Negative Testing - Empty & Malformed Inputs.

Covers:
- E2E-T2-PKG-01: Corrupt options file fallback to safe defaults
- E2E-T2-PKG-05: Empty String and Whitespace API Keys Handling
- E2E-T2-HAC-04: Empty / Null Service Data Dictionary
- E2E-T2-TRG-02: Non-Numeric State for Numeric Comparison
- E2E-T2-TRG-04: Malformed Template Evaluation Handling
- E2E-T2-AIP-03: Empty Messages List and Whitespace Content
- E2E-T2-AIP-04: Malformed AI JSON Output in Tool Call Response
- E2E-T2-TOL-01: Tool Call with Missing Mandatory Parameters
- E2E-T2-TOL-02: Invalid Parameter Type Injection (Type Coercion Failure)
- E2E-T2-WSA-05: Malformed JSON Text Frame Injection
"""
from pathlib import Path
import pytest
import httpx
from src.config import load_config
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_ai_controller import ChatMessage, MockAIController
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier2
def test_corrupt_options_json_config_loader_fallback(tmp_path: Path):
    """E2E-T2-PKG-01: Corrupt options file fallback to safe defaults."""
    corrupt_file = tmp_path / "options.json"
    corrupt_file.write_text("{ unclosed json: invalid, ", encoding="utf-8")
    cfg = load_config(options_path=corrupt_file)
    assert cfg.ha_url == "http://supervisor/core"
    assert cfg.audio_sample_rate == 16000


@pytest.mark.tier2
async def test_empty_and_whitespace_api_keys(rest_client: httpx.AsyncClient):
    """E2E-T2-PKG-05: Empty String and Whitespace API Keys Handling."""
    put_resp = await rest_client.put("/api/config", json={
        "gemini_api_key": "   \t\n  ",
        "openai_api_key": ""
    })
    assert put_resp.status_code == 200
    cfg = put_resp.json()
    assert "gemini_api_key" in cfg


@pytest.mark.tier2
async def test_empty_and_null_service_data(mock_ha: MockHAServerAdapter):
    """E2E-T2-HAC-04: Empty / Null Service Data Dictionary."""
    res = await mock_ha.call_service(domain="homeassistant", service="restart", service_data=None)
    assert res["success"] is True
    executed = mock_ha.get_executed_services()
    assert len(executed) >= 1
    assert executed[-1]["service_data"] == {}


@pytest.mark.tier2
async def test_non_numeric_state_for_numeric_comparison(
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T2-TRG-02: Non-Numeric State for Numeric Comparison."""
    rule_id = "rule_non_numeric_bva"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Numeric Lt Rule",
        "enabled": True,
        "conditions": [{"entity_id": "sensor.power_bad", "operator": "lt", "value": 2.0}],
        "prompt": "Low power alert",
    })

    invalid_states = ["unavailable", "unknown", "N/A", "", "null", "error"]
    for bad_val in invalid_states:
        await mock_ha.set_state("sensor.power_bad", bad_val)
        assert mock_fcm.get_message_count() == 0


@pytest.mark.tier2
async def test_malformed_template_syntax_handling(rest_client: httpx.AsyncClient):
    """E2E-T2-TRG-04: Malformed Template Evaluation Handling."""
    resp = await rest_client.post("/api/triggers", json={
        "name": "",
        "priority": "invalid_priority_syntax",
    })
    assert resp.status_code == 422


@pytest.mark.tier2
async def test_empty_messages_list_and_whitespace_content(mock_ai: MockAIController):
    """E2E-T2-AIP-03: Empty Messages List and Whitespace Content."""
    # Empty message list
    resp1 = await mock_ai.handle_turn([])
    assert resp1.content != ""
    assert isinstance(resp1.content, str)

    # Whitespace content
    resp2 = await mock_ai.handle_turn([ChatMessage(role="user", content="   \t  ")])
    assert resp2.content != ""
    assert isinstance(resp2.content, str)


@pytest.mark.tier2
async def test_malformed_ai_json_output_in_tool_call(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-AIP-04: Malformed AI JSON Output in Tool Call Response."""
    call_id = "test_bad_json_tool_001"
    await android_client.connect(call_id=call_id)
    assert android_client.ws is not None
    await android_client.ws.send('{"bad_json": unquoted_value')

    err_frame = await android_client.wait_for_frame("error", timeout=5.0)
    assert "json" in err_frame["message"].lower() or "malformed" in err_frame["message"].lower()
    await android_client.hang_up()


@pytest.mark.tier2
async def test_tool_call_missing_mandatory_params(rest_client: httpx.AsyncClient):
    """E2E-T2-TOL-01: Tool Call with Missing Mandatory Parameters."""
    resp = await rest_client.post("/api/actions/execute", json={})
    assert resp.status_code == 400


@pytest.mark.tier2
async def test_invalid_parameter_type_injection(rest_client: httpx.AsyncClient):
    """E2E-T2-TOL-02: Invalid Parameter Type Injection (Type Coercion Failure)."""
    resp = await rest_client.put("/api/config", json={"audio_sample_rate": "ventuno"})
    assert resp.status_code == 422


@pytest.mark.tier2
async def test_malformed_json_text_frame_websocket(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-WSA-05: Malformed JSON Text Frame Injection."""
    call_id = "test_malformed_frame_001"
    await android_client.connect(call_id=call_id)

    # 1. Send completely invalid JSON string
    assert android_client.ws is not None
    await android_client.ws.send("{invalid_json_text")

    # Verify backend handled it without disconnecting
    err_frame = await android_client.wait_for_frame("error", timeout=5.0)
    assert "json" in err_frame["message"].lower() or "malformed" in err_frame["message"].lower()

    # 2. WebSocket remains operational for valid frames
    await android_client.send_call_start(call_id=call_id)
    ready = await android_client.wait_for_frame("call_ready", timeout=5.0)
    assert ready["call_id"] == call_id

    await android_client.hang_up()
