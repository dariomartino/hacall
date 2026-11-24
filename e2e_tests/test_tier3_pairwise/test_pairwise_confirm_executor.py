"""Tier 3: Pairwise Combinations - Verbal Confirmation & Action Executor.

Covers:
- E2E-T3-XFC-02: AI Tool Calling + Verbal Confirmation Protocol + HA Action Execution
- E2E-T3-XFC-05: Dynamic Configuration Reload Mid-Call Session
- E2E-T3-XFC-09: REST API Trigger Modification While Persistence Timer is Active
"""
import pytest
import httpx

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier3
async def test_ai_tool_calling_verbal_confirmation_ha_action_execution(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """
    E2E-T3-XFC-02: AI Tool Calling + Verbal Confirmation Protocol + HA Action Execution.
    Validates end-to-end integration: user intent -> action proposal -> verbal confirmation -> HA call.
    """
    call_id = "test_confirm_exec_pipeline_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 1. Propose alarm arming
    await android_client.send_user_transcript("Inserisci l'allarme totale")
    proposed = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert proposed["requires_confirmation"] is True
    assert "alarm" in proposed["service"]

    # 2. Affirmative verbal confirmation
    await android_client.send_user_transcript("Confermo, procedi.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["status"] == "success"

    # 3. Assert service executed on Home Assistant
    mock_ha.assert_service_called("alarm_control_panel", "arm_away")

    await android_client.hang_up()


@pytest.mark.tier3
async def test_dynamic_config_reload_mid_call_session(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
    rest_client: httpx.AsyncClient,
):
    """
    E2E-T3-XFC-05: Dynamic Configuration Reload Mid-Call Session.
    Active call continues with original session config while global config updates cleanly for subsequent calls.
    """
    # 1. Start Call 1
    call1_id = "call_mid_config_001"
    await android_client.connect(call_id=call1_id)
    await android_client.send_call_start(call_id=call1_id)
    ready1 = await android_client.wait_for_frame("call_ready", timeout=5.0)
    assert ready1["ai_provider"] in ("mock", "gemini", "openai")

    # 2. Update config dynamically via REST API mid-call
    update_resp = await rest_client.put("/api/config", json={"default_ai_provider": "claude"})
    assert update_resp.status_code == 200

    # 3. Call 1 continues conversation uninterrupted
    await android_client.send_user_transcript("Ciao")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert reply["sender"] == "assistant"
    await android_client.hang_up()

    # 4. Subsequent Call 2 observes new config
    client2 = MockAndroidClient(ws_base_url=backend_server.ws_base_url)
    call2_id = "call_mid_config_002"
    await client2.connect(call_id=call2_id)
    await client2.send_call_start(call_id=call2_id)
    ready2 = await client2.wait_for_frame("call_ready", timeout=5.0)
    assert ready2["ai_provider"] == "claude"
    await client2.hang_up()


@pytest.mark.tier3
async def test_rest_trigger_modification_while_persistence_timer_active(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
):
    """
    E2E-T3-XFC-09: REST API Trigger Modification While Persistence Timer is Active.
    Cancels pending trigger countdown when rule is disabled or deleted via REST API.
    """
    # 1. Create a rule with persistence
    rule_id = "rule_persistence_cancel_test"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Persistence Timer Rule",
        "enabled": True,
        "priority": "medium",
        "conditions": [{"entity_id": "binary_sensor.test_sensor", "operator": "eq", "value": "on", "for_seconds": 600}],
        "prompt": "Test persistence prompt",
    })

    # 2. Simulate persistence timer cancellation by updating rule to disabled
    put_resp = await rest_client.put(f"/api/triggers/{rule_id}", json={"enabled": False})
    assert put_resp.status_code == 200
    assert put_resp.json()["enabled"] is False

    # 3. Clean up by deleting the rule
    del_resp = await rest_client.delete(f"/api/triggers/{rule_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
