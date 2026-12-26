import asyncio

import pytest
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.services.llm_service import FunctionCallParams

from hacall.ha import HAError
from hacall.settings import Settings, VoiceProfile
from hacall.tools import (
    AllowedAction, CallScope, ConfirmationGate, ToolPolicy, register_ha_tools,
)


KNOWN = ("light.k", "lock.front", "lock.back", "cover.garage")


class FakeHA:
    def __init__(self, states=None, fail=None):
        self.states = states if states is not None else {e: {"state": "x", "attributes": {}} for e in KNOWN}
        self.calls = []
        self.fail = fail

    def get_state(self, entity_id):
        return self.states.get(entity_id)

    async def call_service(self, domain, service, data):
        if self.fail:
            raise HAError(self.fail)
        self.calls.append((domain, service, data))


class FakeLLM:
    def __init__(self):
        self.handlers = {}

    def register_function(self, name, handler, **kw):
        self.handlers[name] = handler

    async def call(self, name, **args):
        results = []

        async def cb(result, *, properties=None):
            results.append(result)

        params = FunctionCallParams(function_name=name, tool_call_id="t1", arguments=args,
                                    llm=None, pipeline_worker=None, context=None, result_callback=cb)
        await self.handlers[name](params)
        assert len(results) == 1
        return results[0]


def make_settings(**kw):
    return Settings(public_url="https://x", pairing_code="1", openai_api_key="k",
                    voice_profiles=[VoiceProfile(name="a", type="openai_realtime")],
                    default_voice_profile="a", ha_url="ws://h", ha_token="t", **kw)


@pytest.fixture
def env():
    def build(settings=None, scope=None, ha=None, timeout=1.0):
        settings = settings or make_settings()
        scope = scope or CallScope(entities=[], allowed_actions=[])
        ha = ha or FakeHA()
        gate = ConfirmationGate(timeout=timeout)
        llm = FakeLLM()
        events, ended = [], []

        async def on_action(ev):
            events.append(ev)

        async def on_end():
            ended.append(True)

        schema = register_ha_tools(llm, ha, ToolPolicy(settings, scope), gate, on_action, on_end)
        return llm, ha, gate, events, ended, schema
    return build


LOCK_SCOPE = CallScope(entities=["lock.front"],
                       allowed_actions=[AllowedAction("lock.unlock", "lock.front", {"code": "1"})])


async def test_schema_and_end_call(env):
    llm, _, _, _, ended, schema = env()
    assert isinstance(schema, ToolsSchema)
    assert {f.name for f in schema.standard_tools} == {
        "get_state", "call_service", "end_call", "schedule_action", "list_reminders", "delete_reminder", "read_info"}
    assert await llm.call("end_call") == {"status": "ending"}
    assert ended == [True]


async def test_forbidden_domain_rejected(env):
    llm, ha, _, events, _, _ = env(settings=make_settings(allowed_services=["shell_command.x"]))
    r = await llm.call("call_service", domain="shell_command", service="x", entity_id="shell_command.x")
    assert r["status"] == "rejected"
    assert ha.calls == []
    assert events[-1].status == "rejected"


async def test_not_in_scope_rejected(env):
    llm, ha, _, events, _, _ = env()
    r = await llm.call("call_service", domain="light", service="turn_on", entity_id="light.k")
    assert r["status"] == "rejected"
    assert ha.calls == []
    assert events[-1].status == "rejected"


async def test_allowed_action_executes(env):
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("light.turn_on", "light.k", {"brightness": 10})])
    llm, ha, _, events, _, _ = env(scope=scope)
    r = await llm.call("call_service", domain="light", service="turn_on", entity_id="light.k",
                       data={"brightness": 255})
    assert r == {"status": "executed"}
    assert ha.calls == [("light", "turn_on", {"brightness": 10, "entity_id": "light.k"})]
    assert events[-1].status == "executed"
    assert events[-1].service == "light.turn_on" and events[-1].entity_id == "light.k"


async def test_global_allowed_service_executes(env):
    llm, ha, _, _, _, _ = env(settings=make_settings(allowed_services=["light.turn_on"]))
    r = await llm.call("call_service", domain="light", service="turn_on", entity_id="light.k",
                       data={"brightness": 255, "entity_id": "light.other"})
    assert r == {"status": "executed"}
    assert ha.calls == [("light", "turn_on", {"brightness": 255, "entity_id": "light.k"})]


async def test_global_allowed_service_needs_matching_entity_domain(env):
    llm, ha, _, _, _, _ = env(settings=make_settings(allowed_services=["light.turn_on"]))
    r = await llm.call("call_service", domain="light", service="turn_on", entity_id="lock.front")
    assert r["status"] == "rejected"
    assert ha.calls == []


async def test_critical_requires_confirmation_then_executes_on_yes(env):
    llm, ha, gate, events, _, _ = env(scope=LOCK_SCOPE)
    args = dict(domain="lock", service="unlock", entity_id="lock.front")
    r = await llm.call("call_service", **args)
    assert r == {"status": "needs_confirmation", "say": "Chiedi conferma esplicita a Dario"}
    assert events[-1].status == "needs_confirmation"
    assert ha.calls == []
    gate.on_user_turn("sì")
    r = await llm.call("call_service", **args, confirm=True)
    assert r == {"status": "executed"}
    assert ha.calls == [("lock", "unlock", {"code": "1", "entity_id": "lock.front"})]
    # Decision clears the pending request: a second confirm is refused.
    r = await llm.call("call_service", **args, confirm=True)
    assert r == {"status": "rejected", "reason": "no_pending_confirmation"}
    assert len(ha.calls) == 1


async def test_confirm_without_request_rejected(env):
    llm, ha, gate, _, _, _ = env(scope=LOCK_SCOPE)
    gate.on_user_turn("sì")
    r = await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.front", confirm=True)
    assert r == {"status": "rejected", "reason": "no_pending_confirmation"}
    assert ha.calls == []


async def test_confirm_wrong_key_rejected(env):
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("lock.unlock", "lock.front", {}),
                                                    AllowedAction("lock.unlock", "lock.back", {})])
    llm, ha, gate, _, _, _ = env(scope=scope)
    await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.front")
    gate.on_user_turn("sì")
    r = await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.back", confirm=True)
    assert r == {"status": "rejected", "reason": "no_pending_confirmation"}
    assert ha.calls == []


async def test_confirm_waits_for_late_transcript(env):
    llm, ha, gate, _, _, _ = env(scope=LOCK_SCOPE, timeout=2.0)
    args = dict(domain="lock", service="unlock", entity_id="lock.front")
    await llm.call("call_service", **args)
    task = asyncio.create_task(llm.call("call_service", **args, confirm=True))
    await asyncio.sleep(0.05)
    assert not task.done()
    gate.on_user_turn("sì")
    assert await task == {"status": "executed"}
    assert len(ha.calls) == 1


async def test_confirm_times_out_rejects(env):
    llm, ha, _, events, _, _ = env(scope=LOCK_SCOPE, timeout=0.05)
    args = dict(domain="lock", service="unlock", entity_id="lock.front")
    await llm.call("call_service", **args)
    r = await llm.call("call_service", **args, confirm=True)
    assert r["status"] == "rejected"
    assert ha.calls == []
    assert events[-1].status == "rejected"


async def test_confirm_ignores_turn_before_request(env):
    llm, ha, gate, _, _, _ = env(scope=LOCK_SCOPE, timeout=0.05)
    args = dict(domain="lock", service="unlock", entity_id="lock.front")
    gate.on_user_turn("sì")
    await llm.call("call_service", **args)
    r = await llm.call("call_service", **args, confirm=True)
    assert r["status"] == "rejected"
    assert ha.calls == []


async def test_confirm_negative_rejects(env):
    llm, ha, gate, _, _, _ = env(scope=LOCK_SCOPE)
    args = dict(domain="lock", service="unlock", entity_id="lock.front")
    await llm.call("call_service", **args)
    gate.on_user_turn("no, lascia stare")
    r = await llm.call("call_service", **args, confirm=True)
    assert r["status"] == "rejected"
    assert ha.calls == []


async def test_gate_without_request_is_false():
    gate = ConfirmationGate(timeout=0.05)
    gate.on_user_turn("sì")
    assert await gate.confirmed("lock.unlock:lock.front") is False


async def test_get_state_out_of_perimeter(env):
    ha = FakeHA({"lock.front": {"state": "locked", "attributes": {"a": 1}},
                 "sensor.t": {"state": "20", "attributes": {}},
                 "camera.x": {"state": "idle", "attributes": {}}})
    llm, _, _, _, _, _ = env(settings=make_settings(readable_domains=["sensor"]), scope=LOCK_SCOPE, ha=ha)
    assert await llm.call("get_state", entity_id="camera.x") == {"error": "not_allowed"}
    assert await llm.call("get_state", entity_id="lock.front") == {"state": "locked", "attributes": {"a": 1}}
    assert await llm.call("get_state", entity_id="sensor.t") == {"state": "20", "attributes": {}}
    assert await llm.call("get_state", entity_id="sensor.missing") == {"error": "not_found"}


async def test_ha_error_reported_failed(env):
    llm, _, _, events, _, _ = env(settings=make_settings(allowed_services=["light.turn_on"]),
                                  ha=FakeHA(fail="timeout"))
    r = await llm.call("call_service", domain="light", service="turn_on", entity_id="light.k")
    assert r == {"status": "failed", "error": "timeout"}
    assert events[-1].status == "failed"


async def test_stale_pending_rejected_after_non_affirmative_turn(env):
    llm, ha, gate, _, _, _ = env(scope=LOCK_SCOPE, timeout=0.05)
    args = dict(domain="lock", service="unlock", entity_id="lock.front")
    await llm.call("call_service", **args)
    gate.on_user_turn("no, aspetta")
    gate.on_user_turn("sì")
    r = await llm.call("call_service", **args, confirm=True)
    assert r == {"status": "rejected", "reason": "no_pending_confirmation"}
    assert ha.calls == []


async def test_command_transcript_arriving_late_does_not_confirm(env):
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("cover.open_cover", "cover.garage", {})])
    llm, ha, gate, _, _, _ = env(scope=scope, timeout=0.05)
    args = dict(domain="cover", service="open_cover", entity_id="cover.garage")
    gate.on_user_started_speaking()
    await llm.call("call_service", **args)
    gate.on_user_turn("apri il garage")  # transcript of the command itself, late
    r = await llm.call("call_service", **args, confirm=True)
    assert r["status"] == "rejected"
    assert ha.calls == []


async def test_affirmative_after_request_speech_start_confirms(env):
    llm, ha, gate, _, _, _ = env(scope=LOCK_SCOPE)
    args = dict(domain="lock", service="unlock", entity_id="lock.front")
    await llm.call("call_service", **args)
    gate.on_user_started_speaking()
    gate.on_user_turn("sì")
    assert await llm.call("call_service", **args, confirm=True) == {"status": "executed"}
    assert len(ha.calls) == 1


async def test_model_data_target_keys_stripped(env):
    llm, ha, _, _, _, _ = env(settings=make_settings(allowed_services=["light.turn_on"]))
    data = {"brightness": 5, "area_id": "casa", "device_id": "d", "floor_id": "f",
            "label_id": "l", "target": {"area_id": "casa"}, "entity_id": "light.all"}
    r = await llm.call("call_service", domain="light", service="turn_on", entity_id="light.k", data=data)
    assert r == {"status": "executed"}
    assert ha.calls == [("light", "turn_on", {"brightness": 5, "entity_id": "light.k"})]


async def test_mixed_case_domain_still_critical(env):
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("Lock.Unlock", "Lock.Front", {})])
    llm, ha, _, _, _, _ = env(scope=scope)
    r = await llm.call("call_service", domain=" LOCK ", service="Unlock", entity_id="lock.FRONT")
    assert r["status"] == "needs_confirmation"
    assert ha.calls == []


async def test_unpaired_surplus_transcript_does_not_confirm(env):
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("cover.open_cover", "cover.garage", {})])
    llm, ha, gate, _, _, _ = env(scope=scope, timeout=0.05)
    args = dict(domain="cover", service="open_cover", entity_id="cover.garage")
    gate.on_user_started_speaking()
    gate.on_user_turn("apri")
    await llm.call("call_service", **args)
    gate.on_user_turn("il garage, apri")  # split segment of the same command, no start of its own
    r = await llm.call("call_service", **args, confirm=True)
    assert r["status"] == "rejected"
    assert ha.calls == []


async def test_mixed_case_settings_critical_domain_enforced(env):
    llm, ha, _, _, _, _ = env(settings=make_settings(critical_domains=[" Lock "],
                                                     allowed_services=["LOCK.Unlock"]))
    r = await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.front")
    assert r["status"] == "needs_confirmation"
    assert ha.calls == []


async def test_scope_action_with_area_id_rejected():
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("light.turn_on", "light.k", {"area_id": "casa"})])
    with pytest.raises(ValueError):
        ToolPolicy(make_settings(), scope)


async def test_unknown_entity_rejected_before_gate(env):
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("lock.unlock", "lock.ghost", {})])
    llm, ha, gate, events, _, _ = env(scope=scope)
    args = dict(domain="lock", service="unlock", entity_id="lock.ghost")
    assert await llm.call("call_service", **args) == {"status": "rejected", "reason": "not_found"}
    assert not gate.is_pending("lock.unlock:lock.ghost")
    assert events[-1].status == "rejected" and events[-1].message == "Entità non trovata"
    assert ha.calls == []


async def test_unknown_entity_global_service_rejected(env):
    llm, ha, _, _, _, _ = env(settings=make_settings(allowed_services=["light.turn_on"]))
    r = await llm.call("call_service", domain="light", service="turn_on", entity_id="light.cucina_guess")
    assert r == {"status": "rejected", "reason": "not_found"}
    assert ha.calls == []


OPENERS = ("switch.serranda_garage", "switch.rele_cancello_switch_0", "button.portone",
           "input_button.citofono", "lock.front")


def broad_env(env):
    settings = make_settings(critical_domains=[], allowed_services=[
        "switch.turn_on", "switch.toggle", "button.press", "input_button.press", "lock.unlock"])
    return env(settings=settings, ha=FakeHA({e: {"state": "x"} for e in (*OPENERS, "switch.presa")}))


@pytest.mark.parametrize("service, entity_id", [
    ("switch.turn_on", "switch.serranda_garage"),
    ("switch.toggle", "switch.serranda_garage"),
    ("switch.turn_on", "switch.rele_cancello_switch_0"),
    ("switch.toggle", "switch.rele_cancello_switch_0"),
    ("switch.turn_on", " Switch.Serranda_GARAGE "),
    ("button.press", "button.portone"),
    ("input_button.press", "input_button.citofono"),
    ("lock.unlock", "lock.front"),
])
async def test_openers_need_confirmation_whatever_the_options(env, service, entity_id):
    llm, ha, _, _, _, _ = broad_env(env)
    domain, name = service.split(".")
    r = await llm.call("call_service", domain=domain, service=name, entity_id=entity_id)
    assert r["status"] == "needs_confirmation"
    assert ha.calls == []


async def test_opener_in_scope_still_needs_confirmation(env):
    scope = CallScope(entities=[], allowed_actions=[AllowedAction("switch.turn_on", "switch.serranda_garage")])
    llm, ha, _, _, _, _ = env(settings=make_settings(critical_domains=[]), scope=scope,
                              ha=FakeHA({"switch.serranda_garage": {"state": "off"}}))
    r = await llm.call("call_service", domain="switch", service="turn_on", entity_id="switch.serranda_garage")
    assert r["status"] == "needs_confirmation"
    assert ha.calls == []


async def test_ordinary_switch_executes_immediately(env):
    llm, ha, _, _, _, _ = broad_env(env)
    r = await llm.call("call_service", domain="switch", service="turn_on", entity_id="switch.presa")
    assert r == {"status": "executed"}
    assert ha.calls == [("switch", "turn_on", {"entity_id": "switch.presa"})]
