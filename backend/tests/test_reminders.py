import asyncio
import contextlib
from datetime import datetime

import pytest

from hacall import automations, reminders, tools
from hacall.ha import HAClient, HAError
from hacall.escalation import EVENT
from hacall.reminders import ReminderError, set_reminder
from hacall.requests import parse_request
from hacall.tools import CallScope, ConfirmationGate, ToolPolicy, register_ha_tools
from tests.fake_ha import TOKEN
from tests.test_tools import FakeLLM, make_settings

NOW = datetime(2026, 12, 25, 16, 30, 20)  # a Friday
ECHOS = {"echo_sala": "Echo Sala", "echo_studio": "Echo Studio"}
NEST, PHONE = "media_player.nest", "notify.mobile_app_telefono"
KNOWN = {**ECHOS, NEST: "Salotto", PHONE: "notifica su telefono", reminders.CALL: "telefonata"}


@pytest.fixture
async def ha(fake_ha):
    fake_ha.services = {"esphome": {"echo_studio_reminder_set": {}, "echo_sala_reminder_set": {},
                                    "echo_sala_alarm_set": {}}, "light": {"turn_on": {}},
                        "script": {"notifica": {"fields": {"altoparlanti": {}}}},
                        "notify": {"mobile_app_telefono": {}, "alexa_media_altro": {}}}
    fake_ha.add_state("person.dario", "not_home", {"friendly_name": "Dario"})
    fake_ha.add_state("binary_sensor.porta_lavatrice", "off", {"friendly_name": "Porta lavatrice"})
    fake_ha.add_state("input_select.lavatrice", "Piena", {"options": ["Spenta", "Piena"]})
    fake_ha.add_state("sensor.temp", "20", {"friendly_name": "Temperatura"})
    fake_ha.add_state("input_text.codice_lavatrice", "4321", {})
    c = HAClient(fake_ha.url, TOKEN, backoff_base=0.05)
    await c.start()
    yield c
    await c.stop()


def remind(ha, **args):
    return set_reminder(ha, KNOWN, {"text": "Stendi", "device": "echo_studio", **args}, NOW)


def only_config(fake_ha):
    (config,) = fake_ha.automation_configs.values()
    return config


async def test_devices(ha, fake_ha):
    def player(name, state="off", platform="cast", uid=None, features=152461, device="d1"):
        fake_ha.entity_registry.append({"entity_id": f"media_player.{name}", "platform": platform,
                                        "unique_id": uid or name, "device_id": device, "area_id": None})
        return fake_ha.set_state(f"media_player.{name}", state, {
            "friendly_name": name.title(), "supported_features": features})

    fake_ha.devices = [{"id": "d1", "manufacturer": "Google Inc.", "model": "Nest Mini", "area_id": "cucina"},
                       {"id": "d2", "manufacturer": "TECHO5", "model": "Echo Show 5", "area_id": None}]
    fake_ha.areas = [{"area_id": "cucina", "name": "Cucina"}]
    await player("altro", platform="music_assistant", uid="u1")  # the same speaker as nest
    await player("nest", uid="u1")
    await player("spento", state="unavailable")
    await player("alexa", platform="alexa_media")
    await player("telecomando", features=153529)
    await player("echo", device="d2")
    await asyncio.sleep(0.05)
    phone = {PHONE: "notifica su telefono", reminders.CALL: "la casa telefona a Dario"}
    assert await reminders.devices(ha) == {**ECHOS, NEST: "Nest / Altro (Nest Mini, Cucina)", **phone}
    fake_ha.fail_type = "config/device_registry/list"
    assert await reminders.devices(ha) == {**ECHOS, **phone}  # the others still work
    fake_ha.services["script"] = {}
    assert await reminders.devices(ha) == {**ECHOS, **phone}


@pytest.mark.parametrize("device, action", [
    (NEST, {"action": "script.notifica", "data": {
        "titolo": "⏰ Promemoria", "messaggio": "Promemoria: Stendi", "livello": "info", "voce": True,
        "altoparlanti": [NEST]}}),
    (PHONE, {"action": PHONE, "data": {"title": "⏰ Promemoria", "message": "Stendi", "data": {
        "priority": "high", "channel": "Promemoria"}}}),
    (reminders.CALL, {"event": "ha_voice_call_request", "event_data": {
        "title": "Stendi", "context": "Dario aveva chiesto di essere chiamato per questo: Stendi", "level": "urgente",
        "dedupe_key": "promemoria Stendi"}}),
])
async def test_other_devices_use_an_automation_even_for_a_plain_time(ha, fake_ha, device, action):
    r = await remind(ha, device=device, time="18:00")
    assert r["status"] == "executed" and (r["time"], r["days"]) == ("18:00", "2026-12-25")
    c = only_config(fake_ha)
    assert c["triggers"] == [{"trigger": "time", "at": "18:00:00"}]
    assert c["actions"] == [action, reminders.SELF_OFF]
    assert not fake_ha.service_calls


async def test_alarm_on_an_echo(ha, fake_ha):
    ring = {"time": "07:00", "label": "Stendi", "on": True, "reminder": False,
            "next": "2026-12-28T07:00:00+01:00"}  # a Monday
    fake_ha.response = {"alarms": [ring]}
    assert (await remind(ha, time="07:00", days="weekdays", alarm=True))["status"] == "executed"
    assert fake_ha.service_calls[:1] == [{"domain": "esphome", "service": "echo_studio_alarm_set", "service_data": {
        "time": "07:00", "days": "mon,tue,wed,thu,fri", "label": "Stendi"}}]
    for alarms in ([], [ring | {"on": False}], [ring | {"reminder": True}], [ring | {"time": "07:30"}],
                   [ring | {"next": ""}], [ring | {"next": "2026-12-26T07:00:00+01:00"}]):  # an older one, on Saturday
        fake_ha.response = {"alarms": alarms}
        with pytest.raises(HAError, match="sveglia"):  # never a wake-up that will not ring
            await remind(ha, time="07:00", days="weekdays", alarm=True)
    fake_ha.response = {"alarms": [ring]}
    with pytest.raises(HAError, match="sveglia"):  # the weekday one is not the one-off asked for
        await remind(ha, time="07:00", days="2026-12-28", alarm=True)
    fake_ha.response = {"alarms": [ring | {"date": "2026-12-28"}]}
    assert (await remind(ha, time="07:00", days="2026-12-28", alarm=True))["status"] == "executed"


@pytest.mark.parametrize("args, time, days", [
    ({"time": "18:00"}, "18:00", "2026-12-25"),
    ({"time": "8:05"}, "08:05", "2026-12-26"),  # already passed today
    ({"time": "09:00", "days": "tomorrow"}, "09:00", "2026-12-26"),
    ({"time": "09:00", "days": "2027-01-03"}, "09:00", "2027-01-03"),
    ({"time": "09:00", "days": "weekdays"}, "09:00", "mon,tue,wed,thu,fri"),
    ({"time": "09:00", "days": "mon, wed"}, "09:00", "mon,wed"),
    ({"in_minutes": 20}, "16:51", "2026-12-25"),  # rounded up
    ({"in_minutes": 480}, "00:31", "2026-12-26"),
])
async def test_time_is_set_on_the_echo(ha, fake_ha, args, time, days):
    r = await remind(ha, **args)
    assert r == {"status": "executed", "time": time, "days": days}
    assert fake_ha.service_calls == [{"domain": "esphome", "service": "echo_studio_reminder_set", "service_data": {
        "time": time, "days": days, "label": "Stendi", "ring_on": ""}}]
    assert not fake_ha.automation_configs


async def test_echo_that_does_not_confirm_is_a_failure(ha, fake_ha):
    fake_ha.response = None
    with pytest.raises(HAError):
        await remind(ha, time="18:00")


async def test_event_becomes_a_one_shot_automation(ha, fake_ha):
    r = await remind(ha, text="Stendi {{ states('x') }}", when={"entity_id": "person.dario", "state": "home"},
                     only_if=[{"entity_id": "input_select.lavatrice", "state": "Piena"}])
    assert r["status"] == "executed" and "warning" not in r
    c = only_config(fake_ha)
    assert c["triggers"] == [{"trigger": "state", "entity_id": "person.dario", "to": "home",
                              "not_from": ["unavailable", "unknown"]}]
    assert c["conditions"] == [{"condition": "state", "entity_id": "input_select.lavatrice", "state": "Piena"}]
    give, refused, off = c["actions"]
    assert give["action"] == "esphome.echo_studio_reminder_set" and off == reminders.SELF_OFF
    # a reminder the Echo refused must not reach SELF_OFF, or it would be deleted unheard
    assert give["response_variable"] == "echo" and refused["then"][0]["error"] is True
    assert "{" not in c["actions"][0]["data"]["label"]  # never run as a template
    assert not fake_ha.service_calls


async def test_repeat_numeric_and_duration(ha, fake_ha):
    await remind(ha, when={"entity_id": "sensor.temp", "below": 18, "for_minutes": 5}, repeat=True)
    c = only_config(fake_ha)
    assert c["triggers"] == [{"trigger": "numeric_state", "entity_id": "sensor.temp", "below": 18,
                              "for": {"seconds": 300}}]
    assert reminders.SELF_OFF not in c["actions"]


async def fire(ha, fake_ha, eid, state="off", last="2026-12-25T18:00:00+00:00"):
    await fake_ha.set_state(eid, state, {"last_triggered": last})
    await asyncio.sleep(0.1)


async def test_only_finished_one_shot_reminders_are_deleted(ha, fake_ha):
    cleaner = reminders.Cleaner(ha)
    when = {"entity_id": "person.dario", "state": "home"}
    for text, extra in (("Una", {}), ("Mai", {}), ("Sempre", {"repeat": True}), ("Persa", {})):
        await remind(ha, text=text, when=when, **extra)
    await automations.create_automation(ha, {"alias": "Altra regola", "actions": [reminders.SELF_OFF]})
    eids = {c["alias"].split()[-1]: e["entity_id"] for e in fake_ha.entity_registry
            for c in [fake_ha.automation_configs[e["unique_id"]]]}

    def left():
        return {c["alias"].split()[-1] for c in fake_ha.automation_configs.values()}

    await fire(ha, fake_ha, eids["Una"], state="on")  # triggered, actions still running
    assert "Una" in left()
    await fire(ha, fake_ha, eids["Mai"], last=None)  # switched off by hand, never fired
    await fire(ha, fake_ha, eids["Sempre"])
    await fire(ha, fake_ha, eids["regola"])
    await fire(ha, fake_ha, eids["Una"])
    assert left() == {"Mai", "Sempre", "Persa", "regola"}
    # finished while the add-on was away: caught on reconnect
    fake_ha.add_state(eids["Persa"], "off", {"last_triggered": "2026-12-25T18:00:00+00:00"})
    await fake_ha.drop_connections()
    await asyncio.sleep(0.5)
    assert left() == {"Mai", "Sempre", "regola"}
    cleaner.close()


@pytest.mark.parametrize("days, condition, once", [
    ("tomorrow", {"condition": "template", "value_template": "{{ now().date().isoformat() == '2026-12-26' }}"}, True),
    ("daily", {"condition": "time", "weekday": list(reminders.WEEKDAYS)}, False),
])
async def test_time_with_conditions(ha, fake_ha, days, condition, once):
    await remind(ha, time="20:00", days=days, only_if=[{"entity_id": "sensor.temp", "above": 5}])
    c = only_config(fake_ha)
    assert c["triggers"] == [{"trigger": "time", "at": "20:00:00"}]
    only_if = {"condition": "numeric_state", "entity_id": "sensor.temp", "above": 5}
    if once:  # over that day even when only_if is false
        assert c["conditions"] == [condition] and c["actions"][0]["if"] == [only_if]
        assert c["actions"][0]["then"][0]["action"] == "esphome.echo_studio_reminder_set"
        assert c["actions"][1:] == [reminders.SELF_OFF]
    else:
        assert c["conditions"] == [condition, only_if] and reminders.SELF_OFF not in c["actions"]


async def test_already_true_event_is_reported(ha):
    r = await remind(ha, when={"entity_id": "input_select.lavatrice", "state": "Piena"})
    assert "già vera" in r["warning"]
    assert "già vera" in (await remind(ha, when={"entity_id": "sensor.temp", "above": 5}))["warning"]
    assert "warning" not in await remind(ha, when={"entity_id": "sensor.temp", "above": 25})


async def test_condition_duration(ha, fake_ha):
    await remind(ha, time="20:00", only_if=[
        {"entity_id": "binary_sensor.porta_lavatrice", "state": "off", "for_minutes": 10}])
    assert only_config(fake_ha)["actions"][0]["if"][0] == {
        "condition": "state", "entity_id": "binary_sensor.porta_lavatrice", "state": "off", "for": {"seconds": 600}}


@pytest.mark.parametrize("args, message", [
    ({}, "orario"),
    ({"time": "18:00", "when": {"entity_id": "person.dario", "state": "home"}}, "non entrambi"),
    ({"time": "25:00"}, "HH:MM"),
    ({"time": "09:00", "days": "today"}, "già passato"),
    ({"time": "09:00", "days": "domani"}, "days non valido"),
    ({"in_minutes": -1}, "positivo"),
    ({"time": "18:00", "text": " "}, "testo"),
    ({"time": "18:00", "device": ["echo_sala"]}, "echo_sala, echo_studio"),
    ({"time": "07:00", "device": NEST, "alarm": True}, "solo su un Echo"),
    ({"when": {"entity_id": "person.dario", "state": "home"}, "alarm": True}, "solo su un Echo"),
    ({"time": "18:00", "device": "echo_bagno"}, "echo_sala, echo_studio"),
    ({"when": {"entity_id": "binary_sensor.porta_lavatrice", "state": "open"}}, "on, off"),
    ({"when": {"entity_id": "input_select.lavatrice", "state": "Finita"}}, "Spenta, Piena"),
    ({"when": {"entity_id": "person.dario"}}, "serve state"),
    ({"when": "quando torno"}, "serve entity_id"),
    ({"when": {"entity_id": "person.dario", "state": "home", "for_minutes": float("nan")}}, "positivo"),
    ({"time": "18:00", "only_if": [{"entity_id": "sensor.temp", "above": 5, "for_minutes": 3}]}, "non vale"),
])
async def test_refused(ha, fake_ha, args, message):
    with pytest.raises(ReminderError, match=message):
        await remind(ha, **args)
    assert not fake_ha.service_calls and not fake_ha.automation_configs


async def test_unknown_entity_gets_candidates_without_secrets(ha):
    with pytest.raises(ReminderError) as e:
        await remind(ha, when={"entity_id": "lavatrice", "state": "on"})
    assert "binary_sensor.porta_lavatrice — Porta lavatrice" in str(e.value)
    assert "input_text" not in str(e.value) and "4321" not in str(e.value)
    with pytest.raises(ReminderError, match="inesistente"):  # no guessing the code either
        await remind(ha, when={"entity_id": "input_text.codice_lavatrice", "state": "4321"})


async def test_ha_rejecting_the_automation(ha, fake_ha):
    fake_ha.validate_error = "boom"
    with pytest.raises(ReminderError, match="boom"):
        await remind(ha, when={"entity_id": "person.dario", "state": "home"})
    assert not fake_ha.automation_configs


async def test_tool_reports_each_outcome(ha, fake_ha, monkeypatch):
    llm, events, started = FakeLLM(), [], []

    async def on_action(ev):
        events.append((ev.status, ev.service))

    async def on_end():
        pass

    def register(devices):
        scope = CallScope(entities=[], allowed_actions=[], reminder_devices=devices)
        return register_ha_tools(llm, ha, ToolPolicy(make_settings(), scope), ConfirmationGate(), on_action, on_end,
                                 lambda: started.append(1))

    assert "set_reminder" not in {t.name for t in register({}).standard_tools}
    assert "set_reminder" not in llm.handlers
    assert "set_reminder" in {t.name for t in register(ECHOS).standard_tools}
    args = {"text": "Stendi", "device": "echo_sala"}
    for _ in range(2):  # asked again later in the call: a new reminder, not the old answer
        assert (await llm.call("set_reminder", **args, in_minutes=5))["status"] == "executed"
    assert len(fake_ha.service_calls) == 2
    started.pop()
    events.pop()
    assert (await llm.call("set_reminder", **args))["status"] == "rejected"
    assert len(started) == 1  # a refused request sent nothing: the fallback voice stays available
    fake_ha.fail_next_service("offline")
    assert await llm.call("set_reminder", **args, in_minutes=6) == {"status": "failed", "error": "offline"}
    assert events == [(s, "esphome.echo_sala_reminder_set") for s in ("executed", "rejected", "failed")]
    # Dario talks over the AI: the handler is cancelled, the reminder is not; a retry does not duplicate it
    before = len(fake_ha.service_calls)
    task = asyncio.create_task(llm.call("set_reminder", **args, in_minutes=7))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    assert (await llm.call("set_reminder", **args, in_minutes=7))["status"] == "executed"
    assert len(fake_ha.service_calls) == before + 1 and len(events) == 4
    # interrupted and never retried: after a while the same words are a new request
    monkeypatch.setattr(tools, "REMINDER_RETRY", 0.05)
    task = asyncio.create_task(llm.call("set_reminder", **args, in_minutes=8))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.2)
    assert (await llm.call("set_reminder", **args, in_minutes=8))["status"] == "executed"
    assert len(fake_ha.service_calls) == before + 3


async def test_one_failing_delete_does_not_keep_the_others(ha, fake_ha, monkeypatch):
    for text in ("Una", "Due"):
        await remind(ha, text=text, when={"entity_id": "person.dario", "state": "home"})
    for e in list(fake_ha.entity_registry):
        await fake_ha.set_state(e["entity_id"], "off", {"last_triggered": "2026-12-25T18:00:00+00:00"})
    await asyncio.sleep(0.05)
    delete, tried = automations.delete_rule, []

    async def flaky(ha, rule_id):
        tried.append(rule_id)
        if len(tried) == 1:
            raise HAError("http 500")
        await delete(ha, rule_id)

    monkeypatch.setattr(automations, "delete_rule", flaky)
    await reminders.delete_done(ha)
    assert len(tried) == 2 and len(fake_ha.automation_configs) == 1


async def test_a_time_a_few_seconds_away_is_refused(ha, fake_ha):
    now = NOW.replace(second=50)
    with pytest.raises(ReminderError, match="pochi secondi"):
        await set_reminder(ha, KNOWN, {"text": "Stendi", "device": NEST, "time": "16:31"}, now)
    assert not fake_ha.automation_configs


def test_the_call_reminder_is_a_valid_request():
    (action,) = reminders._give(reminders.CALL, "x" * 200)
    assert action["event"] == EVENT
    assert parse_request(action["event_data"], None, 0).level == "urgente"


def act_tools(ha, visible=(), **settings):
    llm, events = FakeLLM(), []

    async def on_action(ev):
        events.append((ev.status, ev.service, ev.entity_id))

    async def on_end():
        pass

    scope = CallScope(entities=[], allowed_actions=[], reminder_devices=ECHOS, visible=set(visible))
    register_ha_tools(llm, ha, ToolPolicy(make_settings(**settings), scope), ConfirmationGate(), on_action, on_end)
    return llm, events


async def test_schedule_action(ha, fake_ha):
    fake_ha.add_state("light.sala", "on", {"friendly_name": "Luce sala"})
    await ha.stop()
    await ha.start()
    llm, events = act_tools(ha, allowed_services=["light.turn_off"])
    r = await llm.call("schedule_action", domain="Light", service="turn_off", entity_id="light.sala", in_minutes=20,
                       data={"transition": 2, "area_id": "tutta"})
    assert r["status"] == "executed" and r["time"]
    c = only_config(fake_ha)
    assert c["alias"] == "⏳ Azione · light.turn_off su Luce sala"
    assert c["actions"] == [{"action": "light.turn_off", "data": {"transition": 2, "entity_id": "light.sala"},
                             "continue_on_error": True}, reminders.SELF_OFF]
    assert not fake_ha.service_calls  # nothing now
    assert events == [("executed", "light.turn_off", "light.sala")]
    # the Cleaner removes it once done, like a reminder
    await fake_ha.set_state(fake_ha.entity_registry[0]["entity_id"], "off", {"last_triggered": "2026-12-25T18:00:00Z"})
    await asyncio.sleep(0.05)
    await reminders.delete_done(ha)
    assert not fake_ha.automation_configs


@pytest.mark.parametrize("args, reason", [
    ({"domain": "lock", "service": "unlock", "entity_id": "lock.casa", "in_minutes": 5}, "critica"),
    ({"domain": "switch", "service": "turn_on", "entity_id": "switch.serranda_garage", "in_minutes": 5}, "critica"),
    ({"domain": "automation", "service": "turn_off", "entity_id": "automation.allarme", "in_minutes": 5}, "critica"),
    ({"domain": "cover", "service": "open_cover", "entity_id": "cover.sala", "in_minutes": 5}, "not_allowed"),
    ({"domain": "light", "service": "turn_off", "entity_id": "light.finta", "in_minutes": 5}, "not_found"),
    ({"domain": "light", "service": "turn_off", "entity_id": "light.sala"}, "orario"),
    ({"domain": "light", "service": "turn_off", "entity_id": "light.sala", "in_minutes": 5,
      "data": {"effect": ["{{ states('input_text.codice_lavatrice') }}"]}}, "graffe"),
    ({"domain": "light", "service": "turn_off", "entity_id": "light.sala", "in_minutes": 5, "data": "x"}, "not_allowed"),
])
async def test_schedule_action_refused(ha, fake_ha, args, reason):
    for eid in ("light.sala", "lock.casa", "switch.serranda_garage", "automation.allarme", "cover.sala"):
        fake_ha.add_state(eid, "on", {})
    await ha.stop()
    await ha.start()
    llm, events = act_tools(ha, allowed_services=["light.turn_off", "lock.unlock", "switch.turn_on",
                                                  "automation.turn_off"])
    r = await llm.call("schedule_action", **args)
    assert r["status"] == "rejected" and reason in r["reason"]
    assert events[0][0] == "rejected" and not fake_ha.automation_configs and not fake_ha.service_calls


async def test_list_and_delete(ha, fake_ha):
    ring = {"id": "a1", "time": "07:00", "days": "weekdays", "label": "Sveglia", "on": True, "reminder": False}
    fake_ha.responses = {"esphome.echo_sala_alarms_list": {"alarms": [ring]},
                         "esphome.echo_studio_alarms_list": "offline"}
    await remind(ha, when={"entity_id": "person.dario", "state": "home"},
                 only_if=[{"entity_id": "sensor.temp", "below": 18}])
    await automations.create_automation(ha, {"alias": "Altra regola", "actions": []})
    other = next(i for i, c in fake_ha.automation_configs.items() if c["alias"] == "Altra regola")
    llm, events = act_tools(ha)
    listed = await llm.call("list_reminders")
    assert listed["unreachable"] == ["echo_studio"]
    echo, rule = listed["items"]
    assert echo == {"id": "echo_sala:a1", "kind": "sveglia", "device": "echo_sala", "text": "Sveglia",
                    "time": "07:00", "days": "weekdays", "on": True}
    assert rule["kind"] == "promemoria" and "person.dario = home, se sensor.temp < 18" in rule["text"]
    for bad in (other, "echo_sala:a2", None, "echo_studio:a1"):  # never someone else's automation
        assert (await llm.call("delete_reminder", id=bad))["status"] == "rejected"
    assert len(fake_ha.automation_configs) == 2
    assert (await llm.call("delete_reminder", id=rule["id"]))["status"] == "executed"
    assert list(fake_ha.automation_configs) == [other]
    assert (await llm.call("delete_reminder", id="echo_sala:a1"))["status"] == "failed"  # still in the list
    assert {"domain": "esphome", "service": "echo_sala_alarm_delete_id", "service_data": {"id": "a1"}} \
        in fake_ha.service_calls
