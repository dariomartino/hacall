import asyncio

import pytest

from hacall.ha import HAAuthError, HAClient, HAError
from tests.fake_ha import TOKEN


async def wait_for(cond, timeout=3):
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timeout")


@pytest.fixture
async def client(fake_ha):
    fake_ha.add_state("light.x", "off", {"a": 1})
    c = HAClient(fake_ha.url, TOKEN, backoff_base=0.05)
    await c.start()
    yield c
    await c.stop()


async def test_auth_and_initial_states(client):
    assert client.connected
    s = client.get_state("light.x")
    assert s["state"] == "off" and s["attributes"] == {"a": 1} and s["last_changed"]
    assert client.get_state("nope") is None


async def test_state_cache_updates_on_event(client, fake_ha):
    await fake_ha.set_state("light.x", "on")
    await fake_ha.set_state("sensor.y", "5", {"u": "C"})
    await wait_for(lambda: client.get_state("sensor.y"))
    assert client.get_state("light.x")["state"] == "on"
    assert client.get_state("sensor.y")["attributes"] == {"u": "C"}


async def test_call_service_success_and_error(client, fake_ha):
    await client.call_service("light", "turn_on", {"entity_id": "light.x"})
    assert fake_ha.service_calls == [
        {"domain": "light", "service": "turn_on", "service_data": {"entity_id": "light.x"}}]
    fake_ha.fail_next_service("boom")
    with pytest.raises(HAError, match="boom"):
        await client.call_service("light", "turn_on", {})
    await client.fire_event("call_x", {"k": 1})
    assert fake_ha.events == [{"event_type": "call_x", "event_data": {"k": 1}}]


async def test_reconnects_after_server_drop(client, fake_ha):
    await fake_ha.drop_connections()
    await wait_for(lambda: not client.connected)
    fake_ha.add_state("light.z", "on")
    await wait_for(lambda: client.connected and client.get_state("light.z"))
    await fake_ha.set_state("light.x", "on")
    await wait_for(lambda: client.get_state("light.x")["state"] == "on")


async def test_bad_token_raises_on_start(fake_ha):
    c = HAClient(fake_ha.url, "bad", backoff_base=0.05)
    with pytest.raises(HAAuthError):
        await c.start()
    assert not c.connected


async def test_pending_call_fails_on_drop(client, fake_ha):
    fake_ha.hang_next = "call_service"
    t = asyncio.create_task(client.call_service("light", "turn_on", {}))
    await wait_for(lambda: client._pending)
    await fake_ha.drop_connections()
    with pytest.raises(HAError):
        await asyncio.wait_for(t, 2)


async def test_malformed_message_triggers_reconnect(client, fake_ha):
    old = fake_ha._subs[-1][0]
    await fake_ha.send_raw("{not json")
    # observable signal: a new subscribed connection distinct from the one we poisoned
    await wait_for(lambda: fake_ha._subs and fake_ha._subs[-1][0] is not old and not fake_ha._subs[-1][0].closed)
    await fake_ha.set_state("light.q", "on")
    await wait_for(lambda: client.get_state("light.q"))


async def test_command_timeout(fake_ha):
    c = HAClient(fake_ha.url, TOKEN, backoff_base=0.05, command_timeout=0.2)
    await c.start()
    try:
        fake_ha.hang_next = "call_service"
        with pytest.raises(HAError, match="timeout"):
            await c.call_service("light", "turn_on", {})
    finally:
        await c.stop()


async def test_exposed_entities_only_those_exposed_to_assist(client, fake_ha):
    fake_ha.exposed = {"light.x": {"conversation": True}, "switch.y": {"conversation": False, "cloud.alexa": True}}
    assert await client.exposed_entities() == {"light.x"}
