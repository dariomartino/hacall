import time

import pytest
import yaml

from hacall import rulegen
from hacall.ha import HAClient
from hacall.settings import Settings, VoiceProfile
from tests.fake_ha import TOKEN

GOOD = {
    "alias": "Porta aperta di notte",
    "summary": "Ti chiamo subito se la porta d'ingresso resta aperta 10 minuti di notte.",
    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.porta", "to": "on", "for": {"minutes": 10}}],
    "conditions": [{"condition": "time", "after": "23:00:00", "before": "07:00:00"}],
    "request": {"title": "Porta d'ingresso aperta", "context": "Aperta da 10 minuti.", "level": "urgente",
                "entities": ["binary_sensor.porta"], "allowed_actions": [],
                "resolved_when": [{"entity_id": "binary_sensor.porta", "state": "off"}]},
}


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    async def json(self, system, user):
        self.calls.append((system, user))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
async def ha(fake_ha):
    fake_ha.add_state("binary_sensor.porta", "off", {"friendly_name": "Porta ingresso"})
    fake_ha.add_state("light.soggiorno", "on", {"friendly_name": "Luce soggiorno"})
    c = HAClient(fake_ha.url, TOKEN, backoff_base=0.05)
    await c.start()
    yield c
    await c.stop()


async def test_draft_builds_event_only_automation(ha):
    llm = FakeLLM(GOOD)
    d = await rulegen.generate_draft(ha, llm, "chiamami subito se la porta resta aperta", None, None)
    assert d.automation == {
        "alias": GOOD["alias"], "description": GOOD["summary"], "triggers": GOOD["triggers"],
        "conditions": GOOD["conditions"],
        "actions": [{"event": "ha_voice_call_request", "event_data": GOOD["request"]}], "mode": "single"}
    assert yaml.safe_load(d.yaml) == d.automation
    assert d.summary == GOOD["summary"] and d.alias == GOOD["alias"] and len(d.id) == 32
    system, user = llm.calls[0]
    assert "binary_sensor.porta — Porta ingresso" in system and "chiamami subito" in user


async def test_draft_ignores_llm_actions_and_builds_event_only(ha):
    evil = {**GOOD, "actions": [{"service": "lock.unlock", "entity_id": "lock.porta"}], "mode": "parallel",
            "variables": {"x": 1},
            "request": {**GOOD["request"], "voice_profile": "x", "extra": {"service": "lock.unlock"}}}
    d = await rulegen.generate_draft(ha, FakeLLM(evil), "x", None, None)
    assert set(d.automation) == {"alias", "description", "triggers", "conditions", "actions", "mode"}
    assert d.automation["actions"] == [{"event": "ha_voice_call_request", "event_data": GOOD["request"]}]
    assert d.automation["mode"] == "single" and "lock.unlock" not in d.yaml


async def test_draft_rejects_unknown_entity(ha):
    bad = {**GOOD, "triggers": [{"trigger": "state", "entity_id": ["binary_sensor.cancello"], "to": "on"}]}
    llm = FakeLLM(bad, bad)
    with pytest.raises(rulegen.RuleError) as e:
        await rulegen.generate_draft(ha, llm, "x", None, None)
    assert "binary_sensor.cancello" in e.value.message_it
    assert len(llm.calls) == 2


async def test_draft_retries_once_on_validation_error(ha, fake_ha):
    fake_ha.validate_error = "Unexpected value for trigger"
    llm = FakeLLM(GOOD, GOOD)
    with pytest.raises(rulegen.RuleError) as e:
        await rulegen.generate_draft(ha, llm, "x", None, None)
    assert "Unexpected value for trigger" in e.value.message_it
    assert len(llm.calls) == 2 and "Unexpected value for trigger" in llm.calls[1][1]
    # invalid JSON on first try, good on the retry
    fake_ha.validate_error = None
    llm = FakeLLM(ValueError("Expecting value"), GOOD)
    d = await rulegen.generate_draft(ha, llm, "x", None, None)
    assert d.alias == GOOD["alias"] and len(llm.calls) == 2


async def test_draft_refine_passes_previous_to_llm(ha):
    first = await rulegen.generate_draft(ha, FakeLLM(GOOD), "porta aperta", None, None)
    llm = FakeLLM({**GOOD, "alias": "Porta aperta 20 min"})
    d = await rulegen.generate_draft(ha, llm, "facciamo 20 minuti", first, None)
    user = llm.calls[0][1]
    assert "porta aperta" in user and "facciamo 20 minuti" in user and "binary_sensor.porta" in user
    assert d.alias == "Porta aperta 20 min" and d.id != first.id


async def test_draft_rejects_bad_request_fields(ha):
    bad = {**GOOD, "request": {**GOOD["request"], "level": "altissimo"}}
    with pytest.raises(rulegen.RuleError) as e:
        await rulegen.generate_draft(ha, FakeLLM(bad, bad), "x", None, None)
    assert "level" in e.value.message_it
    with pytest.raises(rulegen.RuleError):
        await rulegen.generate_draft(ha, FakeLLM({"alias": "a"}, {"alias": "a"}), "x", None, None)


@pytest.mark.parametrize("trigger, needle", [
    ({"trigger": "webhook", "webhook_id": "x"}, "webhook"),
    ({"platform": "mqtt", "topic": "x"}, "mqtt"),
    ({"trigger": "event", "event_type": "ha_voice_call_request"}, "HA Voice Call"),
    ({"trigger": "event", "event_type": ["x", "ha_voice_call_ended"]}, "HA Voice Call"),
])
async def test_draft_rejects_disallowed_triggers(ha, trigger, needle):
    bad = {**GOOD, "triggers": [trigger]}
    llm = FakeLLM(bad, bad)
    with pytest.raises(rulegen.RuleError) as e:
        await rulegen.generate_draft(ha, llm, "x", None, None)
    assert needle in e.value.message_it
    assert len(llm.calls) == 2 and needle in llm.calls[1][1]


async def test_draft_accepts_legacy_platform_and_other_events(ha):
    for trig in ({"platform": "state", "entity_id": "binary_sensor.porta", "to": "on"},
                 {"trigger": "event", "event_type": "zha_event"}):
        d = await rulegen.generate_draft(ha, FakeLLM({**GOOD, "triggers": [trig]}), "x", None, None)
        assert d.automation["triggers"] == [trig]


def _settings(**keys):
    return Settings(pairing_code="1", voice_profiles=[VoiceProfile(name="g", type="gemini_live")],
                    default_voice_profile="g", ha_url="h", ha_token="t", **keys)


def test_build_text_llm_provider_choice():
    g = rulegen.build_text_llm(_settings(google_api_key="g", openai_api_key="o"))
    assert isinstance(g, rulegen.GeminiTextLLM) and g._model == "gemini-flash-latest"
    o = rulegen.build_text_llm(_settings(openai_api_key="o"))
    assert isinstance(o, rulegen.OpenAITextLLM) and o._model == "gpt-5-mini"
    assert rulegen.build_text_llm(_settings(openai_api_key="o", rules_model="gpt-5")).\
        _model == "gpt-5"
    assert rulegen.build_text_llm(_settings()) is None


def test_draft_store_ttl_and_eviction():
    mk = lambda i, t=None: rulegen.Draft(str(i), "t", "s", "a", {}, "", t or time.time())
    s = rulegen.DraftStore(ttl=1800, max_items=20)
    s.put(mk("old", time.time() - 1801))
    assert s.get("old") is None
    for i in range(21):
        s.put(mk(i))
    assert s.get("0") is None and s.get("1") is not None and s.get("20") is not None
    assert s.pop("1").id == "1" and s.pop("1") is None and s.get("1") is None


def test_gemini_text_llm_uses_v1beta():
    from hacall.rulegen import GeminiTextLLM
    assert GeminiTextLLM("AIza-test")._client._api_client._http_options.api_version == "v1beta"


async def test_gemini_text_llm_falls_back_to_lite_when_overloaded():
    from google.genai import errors
    from hacall import rulegen

    llm = rulegen.GeminiTextLLM("AIza-test")
    used = []

    async def call(model, system, user):
        used.append(model)
        if model == rulegen.GEMINI_RULES_MODEL:
            raise errors.ServerError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
        return type("R", (), {"text": '{"ok": 1}'})()

    llm._call = call
    assert await llm.json("s", "u") == {"ok": 1}
    assert used == [rulegen.GEMINI_RULES_MODEL, rulegen.GEMINI_FALLBACK_MODEL]


async def test_gemini_text_llm_real_client_error_is_not_retried():
    from google.genai import errors
    from hacall import rulegen

    llm = rulegen.GeminiTextLLM("AIza-test")

    async def call(model, system, user):
        raise errors.ClientError(404, {"error": {"code": 404, "message": "nope", "status": "NOT_FOUND"}})

    llm._call = call
    with pytest.raises(errors.ClientError):
        await llm.json("s", "u")
