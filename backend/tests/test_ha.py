import asyncio

import pytest

from hacall.ha import HAAuthError, HAClient, HAError, climate_kind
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
    assert client.ready
    calls = []
    client.add_connect_listener(lambda: calls.append(client.ready and client.get_state("light.z")))
    await fake_ha.drop_connections()
    await wait_for(lambda: not client.connected)
    assert not client.ready
    fake_ha.add_state("light.z", "on")
    await wait_for(lambda: client.connected and client.get_state("light.z"))
    await wait_for(lambda: calls)
    assert calls[0]["state"] == "on"  # listener runs once the states are loaded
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


async def test_ha_event_listener_receives_request_and_context(client, fake_ha):
    got = []

    async def cb(data, ctx):
        got.append((data, ctx))

    client.add_event_listener("ha_voice_call_request", cb)
    await fake_ha.drop_connections()  # listener registered late: subscribes on reconnect
    await wait_for(lambda: not client.connected)
    await wait_for(lambda: client.connected)
    await wait_for(lambda: any(t == "ha_voice_call_request" for _, _, t in fake_ha._subs))
    await fake_ha.fire("ha_voice_call_request", {"title": "x"}, "ctx1")
    await wait_for(lambda: got)
    assert got == [({"title": "x"}, "ctx1")]
    await fake_ha.fire("other", {"entity_id": "light.zzz", "new_state": {"state": "on"}})
    await fake_ha.fire("ha_voice_call_request", {"title": "y"}, None)
    await wait_for(lambda: len(got) == 2)
    assert client.get_state("light.zzz") is None


async def test_ha_state_listener_called(client, fake_ha):
    seen = []
    client.add_state_listener(seen.append)
    await fake_ha.set_state("light.x", "on")
    await wait_for(lambda: seen)
    assert seen == ["light.x"] and client.get_state("light.x")["state"] == "on"


def test_climate_kind():
    def kind(attrs):
        return climate_kind({"entity_id": "climate.x", "state": "heat", "attributes": attrs})
    assert kind({"hvac_modes": ["off", "cool", "heat"]}) == kind({"hvac_modes": ["heat_cool"]}) == "climatizzatore"
    assert kind({"hvac_modes": ["off", "auto", "heat"]}) == "termosifone"
    assert kind({}) == kind({"hvac_modes": None}) == kind(None) == "termosifone"


async def test_ha_automation_for_context(client, fake_ha):
    assert client.automation_for_context(None) is None
    await fake_ha.set_state("automation.a", "on")
    await fake_ha.set_state("automation.b", "on")
    await wait_for(lambda: client.get_state("automation.b"))
    client._states["automation.b"]["context"] = {"id": "ctx9"}
    assert client.automation_for_context("ctx9") == "automation.b"
    assert client.automation_for_context("nope") is None


async def test_ha_event_listener_registered_while_connected(client, fake_ha):
    got = []

    async def cb(data, ctx):
        got.append((data, ctx))

    assert client.connected
    client.add_event_listener("ha_voice_call_request", cb)
    await wait_for(lambda: any(t == "ha_voice_call_request" for _, _, t in fake_ha._subs))
    await fake_ha.fire("ha_voice_call_request", {"title": "x"}, "c1")
    await wait_for(lambda: got)
    assert got == [({"title": "x"}, "c1")]
    assert [t for _, _, t in fake_ha._subs].count("ha_voice_call_request") == 1


async def test_large_reply_does_not_drop_connection(client, fake_ha):
    # > aiohttp's 4 MB default max_msg_size, as an entity registry on a big install
    fake_ha.entity_registry = [{"entity_id": f"sensor.s{i}", "name": "x" * 500} for i in range(10_000)]
    reply = await client.command({"type": "config/entity_registry/list"})
    assert len(reply) == 10_000 and client.connected
