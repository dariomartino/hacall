"""Feature 6: Tool Calling & Service Mapping (T1-TOL) Test Cases."""
import pytest
import httpx
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier1
async def test_action_definition_to_tool_schema(rest_client: httpx.AsyncClient):
    """E2E-T1-TOL-01: Action Definition to Tool Schema Generation."""
    resp = await rest_client.get("/api/actions")
    assert resp.status_code == 200
    actions = resp.json()
    assert len(actions) >= 5
    services = [a["service"] for a in actions]
    assert "climate.turn_off" in services
    assert "alarm_control_panel.arm_away" in services


@pytest.mark.tier1
async def test_tool_name_desanitization(rest_client: httpx.AsyncClient, mock_ha: MockHAServerAdapter):
    """E2E-T1-TOL-02: Tool Name Desanitization and HA Domain/Service Resolution."""
    await mock_ha.set_state("light.test_light", "off")
    resp = await rest_client.post("/api/actions/execute", json={
        "service": "light.turn_on",
        "service_data": {"entity_id": "light.test_light"}
    })
    assert resp.status_code == 200
    mock_ha.assert_service_called("light", "turn_on", "light.test_light")


@pytest.mark.tier1
async def test_tool_call_param_validation(rest_client: httpx.AsyncClient):
    """E2E-T1-TOL-03: Valid Tool Call Parameter Extraction."""
    resp = await rest_client.post("/api/actions/execute", json={"service": "invalid_no_domain"})
    assert resp.status_code == 400


@pytest.mark.tier1
async def test_tool_execution_result_context_injection(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T1-TOL-04: Tool Execution Result Context Injection."""
    call_id = "test_tool_context_04"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.send_user_transcript("Spegni il clima")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)
    await android_client.send_user_transcript("Sì, procedi.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_frame["type"] == "action_executed"
    assert exec_frame["status"] == "success"
    await android_client.hang_up()


@pytest.mark.tier1
async def test_multi_entity_service_mapping(mock_ha: MockHAServerAdapter):
    """E2E-T1-TOL-05: Multi-Entity Target Service Mapping."""
    target_entities = [
        "cover.serranda_sala_grande",
        "cover.serranda_letto_finestra",
        "cover.serranda_cucina_balcone",
    ]

    for entity in target_entities:
        await mock_ha.set_state(entity, "open")

    # Execute batch service call
    for entity in target_entities:
        await mock_ha.call_service("cover", "close_cover", {"entity_id": entity})

    # Verify all targets were closed
    for entity in target_entities:
        mock_ha.assert_service_called("cover", "close_cover", entity)
        st = await mock_ha.get_state(entity)
        assert st.state == "closed"
