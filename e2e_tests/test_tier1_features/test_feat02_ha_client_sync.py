"""Feature 2: HA Client & State Sync (T1-HAC) Test Cases."""
from typing import Optional
import pytest
from src.ha_client import HAClientBase, MockHAClient, HomeAssistantClient
from src.models import EntityState


@pytest.mark.tier1
async def test_ha_client_interface_and_connect():
    """E2E-T1-HAC-01: WebSocket Client Connection and Interface Adherence."""
    client = MockHAClient()
    assert isinstance(client, HAClientBase)
    assert client.is_connected() is True
    await client.disconnect()
    assert client.is_connected() is False
    assert await client.connect() is True
    assert client.is_connected() is True


@pytest.mark.tier1
async def test_ha_initial_entity_snapshot():
    """E2E-T1-HAC-02: Initial Entity State Snapshot Ingestion."""
    client = MockHAClient()
    for i in range(10):
        await client.set_state(f"light.fixture_{i}", "off", {"brightness": 0})

    all_states = await client.get_all_states()
    assert len(all_states) == 10
    entity_ids = [s.entity_id for s in all_states]
    for i in range(10):
        assert f"light.fixture_{i}" in entity_ids


@pytest.mark.tier1
async def test_ha_realtime_state_changed_event_propagation():
    """E2E-T1-HAC-03: Real-Time state_changed Event Propagation to Subscribers."""
    client = MockHAClient()
    events = []

    async def listener(new_st: EntityState, old_st: Optional[EntityState]):
        events.append((new_st, old_st))

    client.subscribe_state_changes(listener)
    await client.set_state("climate.gree_ac_sala_sala", "off")
    await client.set_state("climate.gree_ac_sala_sala", "cool", {"temperature": 22.0})

    assert len(events) == 2
    new_st, old_st = events[-1]
    assert new_st.entity_id == "climate.gree_ac_sala_sala"
    assert new_st.state == "cool"
    assert new_st.attributes["temperature"] == 22.0
    assert old_st is not None
    assert old_st.state == "off"


@pytest.mark.tier1
async def test_ha_service_call_execution_and_side_effects():
    """E2E-T1-HAC-04: Home Assistant Service Call Execution & Simulated Physical Side-Effects."""
    client = MockHAClient()
    await client.set_state("climate.gree_ac_sala_sala", "cool")

    res = await client.call_service("climate", "turn_off", {"entity_id": "climate.gree_ac_sala_sala"})
    assert res.success is True

    # Verify executed service was recorded
    assert len(client.executed_services) == 1
    call = client.executed_services[0]
    assert call["domain"] == "climate"
    assert call["service"] == "turn_off"
    assert call["service_data"]["entity_id"] == "climate.gree_ac_sala_sala"

    # Verify simulated physical state updated to off
    updated = await client.get_state("climate.gree_ac_sala_sala")
    assert updated is not None
    assert updated.state == "off"


@pytest.mark.tier1
async def test_homeassistant_client_url_and_headers():
    """E2E-T1-HAC-05: Production HomeAssistantClient URL and Auth Headers."""
    prod_client = HomeAssistantClient(base_url="http://supervisor/core/", token="test_bearer_token")
    assert prod_client.base_url == "http://supervisor/core"
    headers = prod_client._headers()
    assert headers["Authorization"] == "Bearer test_bearer_token"
    assert headers["Content-Type"] == "application/json"
