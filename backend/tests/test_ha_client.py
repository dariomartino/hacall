"""Unit tests for HA Client and MockHAClient implementations."""

import pytest
from src.ha_client import HomeAssistantClient, MockHAClient
from src.models import EntityState


@pytest.mark.asyncio
async def test_mock_client_set_and_get_state(mock_ha_client: MockHAClient):
    """Test setting and retrieving state from MockHAClient."""
    await mock_ha_client.set_state("light.living_room", "on", {"brightness": 255})

    state = await mock_ha_client.get_state("light.living_room")
    assert state is not None
    assert state.entity_id == "light.living_room"
    assert state.state == "on"
    assert state.attributes["brightness"] == 255
    assert state.last_changed is not None
    assert state.last_updated is not None

    non_existent = await mock_ha_client.get_state("light.non_existent")
    assert non_existent is None


@pytest.mark.asyncio
async def test_mock_client_get_all_states(mock_ha_client: MockHAClient):
    """Test retrieving all states from MockHAClient."""
    await mock_ha_client.set_state("climate.ac", "cool")
    await mock_ha_client.set_state("switch.pump", "off")

    all_states = await mock_ha_client.get_all_states()
    assert len(all_states) == 2
    entity_ids = {s.entity_id for s in all_states}
    assert "climate.ac" in entity_ids
    assert "switch.pump" in entity_ids


@pytest.mark.asyncio
async def test_mock_client_subscribe_state_changes(mock_ha_client: MockHAClient):
    """Test that state change callbacks are properly dispatched with new and old states."""
    events = []

    async def on_change(new_state: EntityState, old_state):
        events.append((new_state, old_state))

    mock_ha_client.subscribe_state_changes(on_change)

    # First transition: old_state is None
    await mock_ha_client.set_state("person.dario", "home")
    assert len(events) == 1
    assert events[0][0].state == "home"
    assert events[0][1] is None

    # Second transition: old_state is previous state
    await mock_ha_client.set_state("person.dario", "not_home")
    assert len(events) == 2
    assert events[1][0].state == "not_home"
    assert events[1][1].state == "home"


@pytest.mark.asyncio
async def test_mock_client_call_service_records_history(mock_ha_client: MockHAClient):
    """Test that service calls are recorded in history."""
    res = await mock_ha_client.call_service(
        domain="light",
        service="turn_on",
        service_data={"entity_id": "light.desk", "brightness": 128},
    )

    assert res.success is True
    assert len(mock_ha_client.executed_services) == 1
    call = mock_ha_client.executed_services[0]
    assert call["domain"] == "light"
    assert call["service"] == "turn_on"
    assert call["service_data"]["brightness"] == 128


@pytest.mark.asyncio
async def test_mock_client_simulated_side_effects_climate(mock_ha_client: MockHAClient):
    """Test realistic simulated side-effects on climate entities."""
    ac_id = "climate.gree_ac_sala_sala"
    await mock_ha_client.set_state(ac_id, "cool", {"temperature": 22.0})

    # Climate turn_off side-effect
    await mock_ha_client.call_service(
        domain="climate",
        service="turn_off",
        service_data={"entity_id": ac_id},
    )

    updated = await mock_ha_client.get_state(ac_id)
    assert updated.state == "off"


@pytest.mark.asyncio
async def test_mock_client_simulated_side_effects_alarm(mock_ha_client: MockHAClient):
    """Test realistic simulated side-effects on alarm panels."""
    alarm_id = "alarm_control_panel.casa"
    await mock_ha_client.set_state(alarm_id, "disarmed")

    await mock_ha_client.call_service(
        domain="alarm_control_panel",
        service="arm_away",
        service_data={"entity_id": alarm_id},
    )

    updated = await mock_ha_client.get_state(alarm_id)
    assert updated.state == "armed_away"


@pytest.mark.asyncio
async def test_mock_client_simulated_side_effects_cover_switch(mock_ha_client: MockHAClient):
    """Test simulated side effects for covers and switches."""
    cover_id = "cover.serranda_sala_grande"
    switch_id = "switch.elettrovalvola_generale"

    await mock_ha_client.set_state(cover_id, "open")
    await mock_ha_client.set_state(switch_id, "on")

    await mock_ha_client.call_service("cover", "close_cover", {"entity_id": cover_id})
    await mock_ha_client.call_service("switch", "turn_off", {"entity_id": switch_id})

    assert (await mock_ha_client.get_state(cover_id)).state == "closed"
    assert (await mock_ha_client.get_state(switch_id)).state == "off"


def test_mock_client_reset(mock_ha_client: MockHAClient):
    """Test reset cleans up all state, services, and callbacks."""
    mock_ha_client._states["test"] = EntityState(entity_id="test", state="1")
    mock_ha_client._executed_services.append({"call": 1})
    mock_ha_client.reset()

    assert len(mock_ha_client._states) == 0
    assert len(mock_ha_client.executed_services) == 0
    assert len(mock_ha_client._callbacks) == 0


def test_home_assistant_client_headers():
    """Test that production HomeAssistantClient generates correct headers."""
    client = HomeAssistantClient(base_url="http://ha.local:8123", token="secret_bearer_token")
    headers = client._headers()

    assert headers["Authorization"] == "Bearer secret_bearer_token"
    assert headers["Content-Type"] == "application/json"


@pytest.mark.asyncio
async def test_home_assistant_client_connect_failure():
    """Test connection handling when HA instance is unreachable."""
    client = HomeAssistantClient(base_url="http://127.0.0.1:59999", token="dummy")
    connected = await client.connect()
    assert connected is False
    assert client.is_connected() is False
    await client.disconnect()
