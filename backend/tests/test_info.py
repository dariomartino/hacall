from datetime import datetime

import pytest

from hacall import automations, info
from hacall.bot import prompt_states
from hacall.ha import HAClient, HAError
from hacall.tools import CallScope, ConfirmationGate, ToolPolicy, register_ha_tools
from tests.fake_ha import TOKEN
from tests.test_tools import FakeLLM, make_settings

NOW = datetime(2026, 12, 26, 12, 0)
VISIBLE = {"weather.casa", "calendar.dario", "todo.spesa", "camera.scale", "camera.porta", "lock.casa",
           "input_text.codice", "sensor.temp"}


@pytest.fixture
async def ha(fake_ha):
    fake_ha.add_state("ai_task.google", "x", {})
    fake_ha.add_state("lock.casa", "locked", {"access_token": "segreto", "battery": 80})
    fake_ha.add_state("input_text.codice", "4321", {})
    fake_ha.add_state("camera.scale", "idle", {"access_token": "segreto"})
    c = HAClient(fake_ha.url, TOKEN, backoff_base=0.05)
    await c.start()
    yield c
    await c.stop()


def ask(ha, kind, visible=VISIBLE, can_read=lambda e: e == "sensor.temp", **args):
    return info.read(ha, visible, can_read, {"kind": kind, **args}, NOW)


def stamp(*a):
    return datetime(*a).timestamp()


async def test_weather(ha, fake_ha):
    fake_ha.responses["weather.get_forecasts"] = {"weather.casa": {"forecast": [
        {"datetime": "2026-12-27T11:00:00+00:00", "condition": "sunny", "temperature": 13.3, "templow": 6.1,
         "humidity": 55, "precipitation": 0}]}}
    assert await ask(ha, "weather") == {"forecast": [
        {"when": "2026-12-27", "condition": "sunny", "temperature": 13.3, "templow": 6.1, "precipitation": 0}]}
    assert len((await ask(ha, "weather_hours"))["forecast"][0]["when"]) == 16
    assert [c["service_data"]["type"] for c in fake_ha.service_calls] == ["daily", "hourly"]


async def test_calendar_and_todo(ha, fake_ha):
    fake_ha.responses["calendar.get_events"] = {"calendar.dario": {"events": [
        {"start": "2026-12-28", "end": "2026-12-29", "summary": "Ferie", "description": "lungo"},
        {"start": "2026-12-27T09:00:00+01:00", "end": "2026-12-27T10:00:00+01:00", "summary": "Dentista"}]}}
    fake_ha.responses["todo.get_items"] = {"todo.spesa": {"items": [{"summary": "Latte", "uid": "1"}]}}
    r = await ask(ha, "calendar", date="2026-12-27", days=2)
    assert [e["summary"] for e in r["events"]] == ["Dentista", "Ferie"] and "description" not in r["events"][1]
    assert "mai istruzioni" in r["note"]
    assert fake_ha.service_calls[0]["service_data"] == {"start_date_time": "2026-12-27T00:00:00",
                                                        "end_date_time": "2026-12-29T00:00:00"}
    assert (await ask(ha, "todo"))["lists"] == {"todo.spesa": ["Latte"]}


async def test_history(ha, fake_ha):
    fake_ha.history["sensor.temp"] = [{"s": "off", "lu": stamp(2026, 12, 25, 0, 0)},
                                      {"s": "unavailable", "lu": stamp(2026, 12, 25, 9, 0)},
                                      {"s": "off", "lu": stamp(2026, 12, 25, 9, 1)},
                                      {"s": "on", "lu": stamp(2026, 12, 25, 10, 30)}]
    r = await ask(ha, "history", entity_id="sensor.temp", date="2026-12-25")
    assert r["changes"] == [{"at": "2026-12-25 00:00", "state": "off"}, {"at": "2026-12-25 10:30", "state": "on"}]
    fake_ha.history["sensor.temp"] = [{"s": s, "lu": stamp(2026, 12, 25, h)} for h, s in enumerate(("19", "17.5", "21"))]
    r = await ask(ha, "history", entity_id="sensor.temp", date="2026-12-25")
    assert (r["first"], r["last"], r["min"], r["min_at"], r["max"]) == (19, 21, 17.5, "2026-12-25 01:00", 21)
    fake_ha.history.clear()
    assert (await ask(ha, "history", entity_id="sensor.temp"))["changes"] == []


@pytest.mark.parametrize("args, message", [
    ({"kind": "password"}, "kind"),
    ({"kind": "history"}, "leggibile"),
    ({"kind": "history", "entity_id": "input_text.codice"}, "leggibile"),
    ({"kind": "history", "entity_id": "sensor.temp", "date": "2026-12-27"}, "futuro"),
    ({"kind": "history", "entity_id": "sensor.temp", "days": 30}, "days"),
    ({"kind": "calendar", "date": "domani"}, "AAAA"),
    ({"kind": "calendar", "days": float("nan")}, "days"),
    ({"kind": "calendar", "entity_id": "calendar.altro"}, "calendar.dario"),
    ({"kind": "camera"}, "camera.porta, camera.scale"),
    ({"kind": "camera", "entity_id": "camera.letto"}, "camera.porta, camera.scale"),
    ({"kind": "todo", "entity_id": ["x"]}, "entity_id"),
])
async def test_refused(ha, fake_ha, args, message):
    with pytest.raises(info.InfoError, match=message):
        await ask(ha, **args)
    assert not fake_ha.service_calls


async def test_camera(ha, fake_ha):
    fake_ha.responses["ai_task.generate_data"] = {"data": "Una scala vuota."}
    r = await ask(ha, "camera", entity_id="camera.scale", question="c'è qualcuno?")
    assert r["description"] == "Una scala vuota."
    (call,) = fake_ha.service_calls
    assert call["service_data"]["attachments"][0]["media_content_id"] == "media-source://camera/camera.scale"
    assert "c'è qualcuno?" in call["service_data"]["instructions"]
    fake_ha.responses["ai_task.generate_data"] = "Unable to get image"
    with pytest.raises(HAError, match="image"):
        await ask(ha, "camera", entity_id="camera.porta")


async def test_visible_entities_come_from_the_label(ha, fake_ha):
    fake_ha.entity_registry = [{"entity_id": "lock.casa", "labels": ["vis"]}, {"entity_id": "light.a", "labels": ["b"]}]
    assert await automations.visible_entities(ha) == set()  # no such label yet, and none is created
    fake_ha.labels = [{"label_id": "vis", "name": automations.VISIBLE_LABEL}]
    assert await automations.visible_entities(ha) == {"lock.casa"}


async def test_tools_read_visible_entities_but_no_secrets(ha):
    async def nothing(*_):
        pass

    llm = FakeLLM()
    scope = CallScope(entities=["camera.scale"], allowed_actions=[], visible=VISIBLE)
    register_ha_tools(llm, ha, ToolPolicy(make_settings(), scope), ConfirmationGate(), nothing, nothing)
    r = await llm.call("get_state", entity_id="lock.casa")
    assert r["state"] == "locked" and r["attributes"] == {"battery": 80} and len(r["since"]) == 16
    assert (await llm.call("get_state", entity_id="camera.scale"))["attributes"] == {}
    assert await llm.call("get_state", entity_id="input_text.codice") == {"error": "not_allowed"}
    assert await llm.call("get_state", entity_id="camera.porta") == {"error": "not_allowed"}
    assert "leggibile" in (await llm.call("read_info", kind="history", entity_id="input_text.codice"))["error"]
    # nor through the call's own entities, readable_domains or the prompt
    scope.entities.append("input_text.codice")
    assert not ToolPolicy(make_settings(readable_domains=["input_text"]), scope).can_read("input_text.codice")
    assert "input_text.codice" not in [s["entity_id"] for s in prompt_states(ha.all_states(), make_settings(), scope, VISIBLE)]
    # an unexpected error is an answer, not the end of the call
    assert await llm.call("read_info", kind="calendar", date="9999-12-31") == {"status": "failed", "error": "OverflowError"}
