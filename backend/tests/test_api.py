"""API + CallService tests: real Store (tmp), real HAClient against a FakeHA, FakePusher, fake LLM."""
import asyncio
import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from hacall import auth
from hacall.api import create_app
from hacall.bot import Deps
from hacall.ha import HAClient
from hacall.requests import CallRequest
from hacall.tools import AllowedAction
from hacall.settings import Settings, VoiceProfile
from hacall.store import Store
from tests.fake_ha import TOKEN, FakeHA
from tests.fake_push import FakePusher
from tests.fake_llm import FakeRealtimeLLM

CODE = "12345678"


@pytest.fixture
def ha_server():
    # Own loop thread: the app under TestClient runs on another loop and must reach the server.
    loop = asyncio.new_event_loop()
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    fake = FakeHA()
    asyncio.run_coroutine_threadsafe(fake.start(), loop).result(5)
    yield fake
    asyncio.run_coroutine_threadsafe(fake.stop(), loop).result(5)
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)
    loop.close()


@pytest.fixture(autouse=True)
def _reset_pair_limiter():
    auth._failures.clear()
    yield
    auth._failures.clear()


@pytest.fixture
def env(tmp_path, ha_server):
    env = SimpleNamespace(script=None, pusher=FakePusher(), ha=ha_server, deps=None, ha_token=TOKEN,
                          fallback=None, llm_factory=None, sentinel=True)

    async def factory():
        settings = Settings(public_url="https://x", pairing_code=CODE, openai_api_key="sk-test",
                            voice_profiles=[VoiceProfile(name="std", type="openai_realtime"),
                                            VoiceProfile(name="gem", type="gemini_live"),
                                            VoiceProfile(name="casc", type="cascaded", stt="deepgram", llm="openai_compatible",
                                                         llm_api_key="SECRET-LLM", tts="piper", tts_base_url="http://p"),
                                            VoiceProfile(name="alt", type="openai_realtime", voice="cedar")],
                            default_voice_profile="std", fallback_voice_profile=env.fallback,
                            ha_url=ha_server.url, ha_token=TOKEN, data_dir=tmp_path,
                            sentinel_enabled=env.sentinel)
        store = await Store.open(tmp_path / "hacall.db")
        env.deps = Deps(settings=settings, store=store, ha=HAClient(ha_server.url, env.ha_token),
                        pusher=env.pusher,
                        llm_factory=env.llm_factory or (lambda profile, s, prompt: FakeRealtimeLLM(env.script)))
        return env.deps

    env.factory = factory
    return env


def client(env, timeout=60.0):
    return TestClient(create_app(env.factory, no_answer_timeout=timeout))


def pair(c, fcm="fcm-1"):
    r = c.post("/api/pair", json={"code": CODE, "device_name": "Pixel"})
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['device_key']}"}
    if fcm:
        assert c.put("/api/device/fcm-token", json={"token": fcm}, headers=h).status_code == 204
    return h


def start(c, h, env, **body):
    r = c.post("/api/calls/test", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["call_id"], env.pusher.sent[-1][1]["call_token"]


def wait_until(pred, what=""):
    deadline = time.monotonic() + 5
    while not (v := pred()):
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)
    return v


def get_call(c, h, call_id):
    return c.get(f"/api/calls/{call_id}", headers=h).json()


def wait_status(c, h, call_id, status):
    return wait_until(lambda: (r := get_call(c, h, call_id))["status"] == status and r, status)


def read_until_close(ws):
    """Text messages until the server closes; returns (messages, close code)."""
    msgs = []
    while (m := ws.receive())["type"] != "websocket.close":
        if m.get("text"):
            msgs.append(json.loads(m["text"]))
    return msgs, m.get("code")


async def goodbye(llm):
    await llm.say("Ciao Dario")
    await llm.user_turn()
    await llm.audio_item("i1")
    await llm.transcript("i1", "ciao a te")
    await llm.call("end_call")


def ended_events(env):
    return [e["event_data"] for e in env.ha.events if e["event_type"] == "ha_voice_call_ended"]


# --- tests -------------------------------------------------------------------

def test_pair_and_auth_required(env):
    with client(env) as c:
        assert c.post("/api/pair", json={"code": "nope", "device_name": "x"}).status_code == 401
        assert c.get("/api/calls").status_code == 401
        assert c.get("/api/calls", headers={"Authorization": "Bearer bad"}).status_code == 401
        h = pair(c)
        assert c.get("/api/calls", headers=h).json() == []
        for _ in range(5):
            c.post("/api/pair", json={"code": "nope", "device_name": "x"})
        r = c.post("/api/pair", json={"code": CODE, "device_name": "x"})
        assert r.status_code == 429 and r.json() == {"detail": "too_many_attempts"}


def test_health_and_device_endpoints(env):
    with client(env) as c:
        assert c.get("/health").json() == {"ok": True, "ha_connected": True}
        h = pair(c)
        persona = {"id": "p1", "name": "Ufficiale", "ai_name": "Jarvis", "tone": "formale",
                   "voice_profile": "alt", "is_default": True}
        assert c.put("/api/personas", json=[persona], headers=h).status_code == 204
        assert c.put("/api/personas", json=[persona, {**persona, "id": "p2"}], headers=h).status_code == 400


def test_voice_profiles_reports_availability(env):
    with client(env) as c:
        h = pair(c)
        r = c.get("/api/voice-profiles", headers=h)
        body = r.json()
        by = {p["name"]: p for p in body["profiles"]}
        assert body["default"] == "std"
        assert by["std"] == {"name": "std", "type": "openai_realtime", "model": "gpt-realtime",
                             "voice": "marin", "available": True, "error": None}
        assert by["gem"]["model"] == "" and by["gem"]["voice"] == ""  # never null: the app's DTO is non-null
        assert by["gem"]["available"] is False and "google_api_key mancante" in by["gem"]["error"]
        assert by["casc"]["available"] is False and "deepgram_api_key mancante" in by["casc"]["error"]
        assert "SECRET-LLM" not in r.text and "llm_api_key" not in r.text and "sk-test" not in r.text


def test_test_call_sends_push_with_payload_keys(env):
    with client(env) as c:
        h = pair(c)
        persona = {"id": "p1", "name": "U", "ai_name": "Jarvis", "tone": "formale",
                   "voice_profile": "alt", "is_default": True}
        c.put("/api/personas", json=[persona], headers=h)
        call_id, _ = start(c, h, env, persona_id="p1")
        tokens, payload = env.pusher.sent[-1]
        assert tokens == ["fcm-1"]
        assert set(payload) == {"type", "call_id", "call_token", "title", "persona_id", "level", "ts"}
        assert all(isinstance(v, str) for v in payload.values())
        assert payload["type"] == "incoming_call" and payload["call_id"] == call_id
        assert payload["title"] == "Chiamata di prova" and payload["persona_id"] == "p1"
        call = get_call(c, h, call_id)
        assert call["status"] == "ringing" and call["voice_profile"] == "alt" and call["persona_id"] == "p1"
        assert "call_token_hash" not in call


def test_invalid_fcm_tokens_are_dropped(env):
    env.pusher.invalid = ["fcm-1"]
    with client(env) as c:
        h = pair(c)
        call_id, _ = start(c, h, env)
        c.post(f"/api/calls/{call_id}/decline", json={"reason": "rejected"}, headers=h)
        assert c.post("/api/calls/test", json={}, headers=h).json() == {"detail": "no_device"}


def test_no_device_409(env):
    with client(env) as c:
        h = pair(c, fcm=None)
        r = c.post("/api/calls/test", json={}, headers=h)
        assert r.status_code == 409 and r.json() == {"detail": "no_device"}


def test_busy_409(env):
    with client(env) as c:
        h = pair(c)
        start(c, h, env)
        r = c.post("/api/calls/test", json={}, headers=h)
        assert r.status_code == 409 and r.json() == {"detail": "busy"}


def test_push_unavailable_503(env):
    env.pusher = None
    with client(env) as c:
        h = pair(c)
        r = c.post("/api/calls/test", json={}, headers=h)
        assert r.status_code == 503 and r.json() == {"detail": "push_unavailable"}


def test_ws_rejects_reused_token(env):
    env.script = goodbye
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            read_until_close(ws)
            wait_status(c, h, call_id, "completed")
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            assert read_until_close(ws) == ([], 4401)


def test_ws_rejects_token_of_other_call(env):
    with client(env) as c:
        h = pair(c)
        first, first_token = start(c, h, env)
        assert c.post(f"/api/calls/{first}/decline", json={"reason": "rejected"}, headers=h).status_code == 204
        second, _ = start(c, h, env)
        with c.websocket_connect(f"/ws/call/{second}?token={first_token}") as ws:
            assert read_until_close(ws) == ([], 4401)
        assert get_call(c, h, second)["status"] == "ringing"


def test_ws_not_ringing_4409(env):
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        c.post(f"/api/calls/{call_id}/decline", json={"reason": "no_answer"}, headers=h)
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            assert read_until_close(ws) == ([], 4409)


def test_ws_drop_marks_call_dropped(env):
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            assert ws.receive_json()["type"] == "ready"
            assert get_call(c, h, call_id)["status"] == "active"
            ws.close()
            call = wait_status(c, h, call_id, "dropped")
        assert call["end_reason"] == "dropped" and call["answered_at"] and call["ended_at"]
        start(c, h, env)  # the slot is free again


def test_no_answer_after_timeout(env):
    with client(env, timeout=0.1) as c:
        h = pair(c)
        call_id, _ = start(c, h, env)
        call = wait_status(c, h, call_id, "no_answer")
        assert call["end_reason"] == "no_answer"
        ev = wait_until(lambda: ended_events(env), "ha event")
        assert ev[0]["call_id"] == call_id and ev[0]["status"] == "no_answer"
        start(c, h, env)


def test_call_end_fires_ha_event(env):
    env.script = goodbye
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            read_until_close(ws)
            ev = wait_until(lambda: ended_events(env), "ha event")
        assert ev == [{"call_id": call_id, "title": "Chiamata di prova", "status": "completed", "end_reason": "completed",
                       "voice_profile": "std", "summary": "assistant: Ciao Dario\nuser: ciao a te"}]


def test_history_records_effective_profile(env):
    def factory(profile, settings, prompt):
        if profile.name == "alt":
            raise RuntimeError("429 quota exceeded")
        return FakeRealtimeLLM(goodbye)

    env.fallback, env.llm_factory = "std", factory
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env, voice_profile="alt")
        assert get_call(c, h, call_id)["voice_profile"] == "alt"
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            msgs, _ = read_until_close(ws)
            call = wait_status(c, h, call_id, "completed")
            ev = wait_until(lambda: ended_events(env), "ha event")
        assert msgs[0]["type"] == "ready" and [m["type"] for m in msgs].count("ready") == 1
        assert [m for m in msgs if m["type"] == "hangup"] == [{"type": "hangup", "reason": "completed"}]
        assert call["voice_profile"] == "std" and call["end_reason"] == "completed"
        assert ev[0]["voice_profile"] == "std"
        assert c.get("/api/calls?limit=10&offset=0", headers=h).json()[0]["voice_profile"] == "std"


def test_hangup_frame_reaches_app_before_close(env):
    env.script = goodbye
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            msgs, _ = read_until_close(ws)
            wait_status(c, h, call_id, "completed")
        assert msgs[0]["type"] == "ready"
        assert msgs[-1] == {"type": "hangup", "reason": "completed"}


def test_history_contains_transcript(env):
    env.script = goodbye
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            read_until_close(ws)
            wait_status(c, h, call_id, "completed")
        listed = c.get("/api/calls?limit=10&offset=0", headers=h).json()
        assert [x["call_id"] for x in listed] == [call_id]
        assert c.get("/api/calls?limit=10&offset=1", headers=h).json() == []
        call = get_call(c, h, call_id)
        assert call["end_reason"] == "completed"
        assert [(t["role"], t["text"]) for t in call["transcript"]] == [
            ("assistant", "Ciao Dario"), ("user", "ciao a te")]
        assert call["actions"] == []
        assert c.get("/api/calls/nope", headers=h).status_code == 404


def test_decline_rejected(env):
    with client(env) as c:
        h = pair(c)
        call_id, _ = start(c, h, env)
        assert c.post(f"/api/calls/{call_id}/decline", json={"reason": "rejected"}, headers=h).status_code == 204
        call = get_call(c, h, call_id)
        assert (call["status"], call["end_reason"]) == ("rejected", "rejected") and call["ended_at"]
        ev = wait_until(lambda: ended_events(env), "ha event")
        assert ev[0]["status"] == "rejected"
        start(c, h, env)  # slot freed


def test_decline_not_ringing_409(env):
    with client(env) as c:
        h = pair(c)
        call_id, _ = start(c, h, env)
        c.post(f"/api/calls/{call_id}/decline", json={"reason": "rejected"}, headers=h)
        r = c.post(f"/api/calls/{call_id}/decline", json={"reason": "no_answer"}, headers=h)
        assert r.status_code == 409
        assert c.post("/api/calls/nope/decline", json={"reason": "rejected"}, headers=h).status_code == 409
        assert c.post(f"/api/calls/{call_id}/decline", json={"reason": "bogus"}, headers=h).status_code == 422


def test_startup_fails_stale_calls(env):
    with client(env) as c:
        h = pair(c)
        call_id, _ = start(c, h, env)
    with client(env) as c:
        call = get_call(c, h, call_id)
        assert (call["status"], call["end_reason"]) == ("failed", "restart")
        start(c, h, env)


def test_lifespan_starts_sentinel_when_enabled(env):
    with client(env) as c:
        assert c.app.state.sentinel is not None
    env.sentinel = False
    with client(env) as c:
        assert c.app.state.sentinel is None


PERSONA = {"id": "p1", "name": "U", "ai_name": "Jarvis", "tone": "formale",
           "voice_profile": None, "is_default": False}
API_ROUTES = sorted((m, r.path) for r in create_app(None).routes
                    if r.path.startswith("/api") and r.path != "/api/pair" for m in r.methods)


def test_docs_routes_disabled(env):
    with client(env) as c:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert c.get(path).status_code == 404


@pytest.mark.parametrize("method,path", API_ROUTES)
def test_all_api_routes_require_auth(env, method, path):
    url = path.replace("{call_id}", "x")
    with client(env) as c:
        for headers in ({}, {"Authorization": "Bearer nope"}):
            r = c.request(method, url, json={}, headers=headers)
            assert (r.status_code, r.json()) == (401, {"detail": "unauthorized"})


def test_ha_auth_failure_degraded_start(env):
    env.ha_token = "wrong"
    with client(env) as c:
        assert c.get("/health").json() == {"ok": True, "ha_connected": False}
        pair(c)


def test_personas_validation(env):
    with client(env) as c:
        h, other = pair(c), pair(c, fcm=None)
        assert c.put("/api/personas", json=[PERSONA], headers=other).status_code == 204
        r = c.put("/api/personas", json=[{**PERSONA, "id": "a"}, {**PERSONA, "id": "a"}], headers=h)
        assert (r.status_code, r.json()) == (400, {"detail": "invalid_personas"})
        for bad in ([{**PERSONA, "id": f"x{i}"} for i in range(21)],
                    [{**PERSONA, "id": "x" * 65}], [{**PERSONA, "name": "n" * 61}],
                    [{**PERSONA, "ai_name": "n" * 61}], [{**PERSONA, "tone": "rude"}]):
            r = c.put("/api/personas", json=bad, headers=h)
            assert (r.status_code, r.json()) == (422, {"detail": "invalid_request"})
        assert c.put("/api/personas", json=[{**PERSONA, "id": f"x{i}"} for i in range(20)],
                     headers=h).status_code == 204


def test_repair_takes_over_persona_ids(env):
    with client(env) as c:
        a, b = pair(c), pair(c, fcm=None)
        assert c.put("/api/personas", json=[PERSONA], headers=a).status_code == 204
        p1 = {**PERSONA, "is_default": True}
        assert c.put("/api/personas", json=[p1], headers=b).status_code == 204
        start(c, b, env)
        assert env.pusher.sent[-1][1]["persona_id"] == PERSONA["id"]


def test_unknown_persona_is_not_pushed(env):
    with client(env) as c:
        h = pair(c)
        call_id, _ = start(c, h, env, persona_id="ghost")
        assert env.pusher.sent[-1][1]["persona_id"] == ""
        assert get_call(c, h, call_id)["persona_id"] is None


def test_unknown_voice_profile_422(env):
    with client(env) as c:
        h = pair(c)
        r = c.post("/api/calls/test", json={"voice_profile": "nope"}, headers=h)
        assert (r.status_code, r.json()) == (422, {"detail": "unknown_voice_profile"})
        assert env.pusher.sent == []
        start(c, h, env)  # the slot was not taken


def test_validation_error_is_a_string(env):
    with client(env) as c:
        r = c.post("/api/pair", json={})
        assert (r.status_code, r.json()) == (422, {"detail": "invalid_request"})


def test_body_too_large_413(env):
    big = b'{"code":"' + b"1" * (64 * 1024) + b'","device_name":"x"}'
    with client(env) as c:
        r = c.post("/api/pair", content=big, headers={"Content-Type": "application/json"})
        assert (r.status_code, r.json()) == (413, {"detail": "too_large"})
        streamed = c.post("/api/pair", content=iter([big[:1000], big[1000:]]),
                          headers={"Content-Type": "application/json"})
        assert (streamed.status_code, streamed.json()) == (413, {"detail": "too_large"})
        assert c.post("/api/pair", json={"code": CODE, "device_name": "x"}).status_code == 200


def test_add_to_ringing_call_extends_context_and_scope(env):
    prompts, reads = [], []

    async def script(llm):
        reads.append(await llm.call("get_state", entity_id="sensor.garage"))
        await goodbye(llm)

    def factory(profile, settings, prompt):
        prompts.append(prompt)
        return FakeRealtimeLLM(script)

    env.llm_factory = factory
    env.ha.add_state("sensor.garage", "open")
    req = CallRequest(id="r2", title="Garage aperto", context="Il garage è aperto", level="urgente",
                      dedupe_key="k", created_at=0, entities=["sensor.garage"],
                      allowed_actions=[AllowedAction("cover.close_cover", "cover.garage")])
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        svc = c.app.state.calls
        assert c.portal.call(svc.add_to_call, call_id, req) is True
        assert "Nuova segnalazione: Garage aperto. Il garage è aperto" in get_call(c, h, call_id)["context"]
        scope = svc._scopes[call_id]
        assert "sensor.garage" in scope.entities
        assert AllowedAction("cover.close_cover", "cover.garage") in scope.allowed_actions
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            read_until_close(ws)
            wait_status(c, h, call_id, "completed")
        assert "Il garage è aperto" in prompts[0]
        assert "state" in reads[0]  # the request's entity joined the call's read scope
        assert c.portal.call(svc.add_to_call, call_id, req) is False  # ended: neither ringing nor active


def test_add_to_call_during_token_check_reaches_prompt(env, monkeypatch):
    from hacall import calls as calls_mod
    prompts = []

    def factory(profile, settings, prompt):
        prompts.append(prompt)
        return FakeRealtimeLLM(goodbye)

    env.llm_factory = factory
    req = CallRequest(id="r3", title="Garage aperto", context="Il garage è aperto", level="urgente",
                      dedupe_key="k", created_at=0)
    real = calls_mod.consume_call_token

    async def racing(store, call_id, token, now):
        call = await real(store, call_id, token, now)  # record read before the merge: stale
        await svc.add_to_call(call_id, req)
        return call

    monkeypatch.setattr(calls_mod, "consume_call_token", racing)
    with client(env) as c:
        h = pair(c)
        call_id, token = start(c, h, env)
        svc = c.app.state.calls
        with c.websocket_connect(f"/ws/call/{call_id}?token={token}") as ws:
            read_until_close(ws)
            wait_status(c, h, call_id, "completed")
        assert "Il garage è aperto" in prompts[0]


def test_respond_api_errors(env):
    with client(env) as c:
        h = pair(c)
        assert c.post("/api/requests/x/respond", json={"action": "ignore"}).status_code == 401
        assert c.post("/api/requests/nope/respond", json={"action": "ignore"}, headers=h).status_code == 404
        assert c.post("/api/requests/nope/respond", json={"action": "bad"}, headers=h).status_code == 422
        r = c.portal.call(c.app.state.escalation.submit, {"title": "T", "level": "info"}, None)
        assert c.post(f"/api/requests/{r.id}/respond", json={"action": "ignore"}, headers=h).status_code == 409
        r = c.post(f"/api/requests/{r.id}/respond", json={"action": "suppress"}, headers=h)
        assert r.status_code == 200 and r.json() == {"status": "info_sent"}


def test_escalated_call_push_carries_links(env):
    with client(env) as c:
        pair(c)
        c.portal.call(c.app.state.escalation.submit, {"title": "Campanello", "level": "urgente",
                                                      "links": [{"title": "Parla", "uri": "app://p"}]}, None)
        wait_until(lambda: env.pusher.sent, "incoming call push")
        assert json.loads(env.pusher.sent[-1][1]["links"]) == [{"title": "Parla", "uri": "app://p"}]


def test_requests_list_api(env):
    with client(env) as c:
        h = pair(c)
        r = c.portal.call(c.app.state.escalation.submit, {"title": "T", "context": "why", "level": "normale"}, None)
        out = c.get("/api/requests", headers=h).json()
        assert len(out) == 1 and out[0]["id"] == r.id
        assert set(out[0]) == {"id", "title", "context", "level", "status", "outcome", "created_at", "call_id"}
        assert c.post(f"/api/requests/{r.id}/respond", json={"action": "ignore"}, headers=h).json() == {"status": "ignored"}
        assert c.get("/api/requests", headers=h).json()[0]["outcome"] == "Ignorata"


# ---- rules API ----

RULE_DRAFT = {
    "alias": "Porta aperta", "summary": "Ti chiamo se la porta resta aperta.",
    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.porta", "to": "on", "for": {"minutes": 10}}],
    "conditions": [],
    "request": {"title": "Porta aperta", "context": "Aperta da 10 minuti.", "level": "urgente",
                "entities": ["binary_sensor.porta"], "allowed_actions": [], "resolved_when": []},
}


class _TextLLM:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def json(self, system, user):
        return self.replies.pop(0)


def rules_client(env, monkeypatch, *replies, llm=True):
    env.ha.add_state("binary_sensor.porta", "off", {"friendly_name": "Porta"})
    fake = _TextLLM(*replies) if llm else None
    monkeypatch.setattr("hacall.api.build_text_llm", lambda s: fake)
    c = client(env)
    c.__enter__()
    return c, pair(c)


def draft(c, h, text="chiamami se la porta resta aperta", **kw):
    return c.post("/api/rules/draft", json={"text": text, **kw}, headers=h)


def test_draft_then_create_rule(env, monkeypatch):
    c, h = rules_client(env, monkeypatch, RULE_DRAFT)
    r = draft(c, h)
    assert r.status_code == 200
    d = r.json()
    assert d["level"] == "urgente" and d["alias"] == "Porta aperta" and "binary_sensor.porta" in d["yaml"]
    assert d["actions"] == []
    assert env.ha.automation_configs == {}
    r = c.post("/api/rules", json={"draft_id": d["draft_id"]}, headers=h)
    assert r.status_code == 201 and r.json()["alias"] == "Porta aperta"
    rid = r.json()["id"]
    assert [x["id"] for x in c.get("/api/rules", headers=h).json()] == [rid]
    g = c.get(f"/api/rules/{rid}", headers=h).json()
    assert g["id"] == rid and "ha_voice_call_request" in g["yaml"]


def test_create_consumes_draft_once(env, monkeypatch):
    c, h = rules_client(env, monkeypatch, RULE_DRAFT)
    did = draft(c, h).json()["draft_id"]
    assert c.post("/api/rules", json={"draft_id": did}, headers=h).status_code == 201
    assert c.post("/api/rules", json={"draft_id": did}, headers=h).status_code == 404
    assert c.post("/api/rules", json={"draft_id": "nope"}, headers=h).status_code == 404
    assert len(env.ha.automation_configs) == 1
    assert draft(c, h, previous_draft_id="nope").status_code == 404


def test_rules_api_refuses_unlabeled_automation(env, monkeypatch):
    c, h = rules_client(env, monkeypatch)
    env.ha.automation_configs["x1"] = {"alias": "Mia"}
    env.ha.entity_registry.append({"entity_id": "automation.mia", "unique_id": "x1", "platform": "automation",
                                   "device_id": None, "area_id": None, "labels": []})
    env.ha.add_state("automation.mia", "on", {"id": "x1"})
    assert c.get("/api/rules/x1", headers=h).status_code == 404
    assert c.put("/api/rules/x1/enabled", json={"enabled": False}, headers=h).status_code == 404
    assert c.delete("/api/rules/x1", headers=h).status_code == 404
    assert "x1" in env.ha.automation_configs


def test_draft_503_without_llm(env, monkeypatch):
    c, h = rules_client(env, monkeypatch, llm=False)
    r = draft(c, h)
    assert r.status_code == 503 and r.json()["detail"] == "rules_llm_unavailable"


def test_draft_422_message(env, monkeypatch):
    bad = {**RULE_DRAFT, "triggers": [{"trigger": "state", "entity_id": "binary_sensor.cancello", "to": "on"}]}
    c, h = rules_client(env, monkeypatch, bad, bad)
    r = draft(c, h)
    assert r.status_code == 422 and "binary_sensor.cancello" in r.json()["detail"]
    assert env.ha.automation_configs == {}


def test_rules_require_device_auth(env, monkeypatch):
    c, h = rules_client(env, monkeypatch)
    assert c.get("/api/rules").status_code == 401
    assert c.post("/api/rules/draft", json={"text": "x"}).status_code == 401


def test_toggle_and_delete_rule(env, monkeypatch):
    c, h = rules_client(env, monkeypatch, RULE_DRAFT)
    did = draft(c, h).json()["draft_id"]
    rid = c.post("/api/rules", json={"draft_id": did}, headers=h).json()["id"]
    assert c.put(f"/api/rules/{rid}/enabled", json={"enabled": False}, headers=h).status_code == 204
    assert env.ha.service_calls[-1]["service"] == "turn_off"  # fake HA does not flip the state
    assert c.delete(f"/api/rules/{rid}", headers=h).status_code == 204
    assert c.get("/api/rules", headers=h).json() == []


def test_draft_lists_allowed_actions(env, monkeypatch):
    env.ha.add_state("light.ingresso", "off", {"friendly_name": "Luce"})
    acts = [{"service": "light.turn_on", "entity_id": "light.ingresso", "auto_ok": True},
            {"service": "light.turn_off", "entity_id": "light.ingresso"}]
    c, h = rules_client(env, monkeypatch, {**RULE_DRAFT, "request": {**RULE_DRAFT["request"], "allowed_actions": acts}})
    assert draft(c, h).json()["actions"] == [
        {"service": "light.turn_on", "entity_id": "light.ingresso", "auto_ok": True},
        {"service": "light.turn_off", "entity_id": "light.ingresso", "auto_ok": False}]


def test_create_502_leaves_no_automation_and_keeps_draft(env, monkeypatch):
    c, h = rules_client(env, monkeypatch, RULE_DRAFT)
    did = draft(c, h).json()["draft_id"]
    env.ha.fail_type = "config/entity_registry/update"
    r = c.post("/api/rules", json={"draft_id": did}, headers=h)
    assert r.status_code == 502 and r.json()["detail"] == "ha_unavailable"
    assert env.ha.automation_configs == {}
    r = c.post("/api/rules", json={"draft_id": did}, headers=h)
    assert r.status_code == 201 and list(env.ha.automation_configs) == [r.json()["id"]]


# ---- sentinel entities API ----

def test_sentinel_entities_list_and_ignore(env):
    fake = env.ha
    fake.add_state("binary_sensor.lavastoviglie_porta", "off", {"friendly_name": "Porta lavastoviglie",
                                                                "device_class": "door"})
    fake.add_state("light.salotto", "on", {"friendly_name": "Luce salotto"})
    fake.add_state("light.ingresso", "on", {"friendly_name": "Luce ingresso"})
    fake.add_state("sensor.temp", "20", {"device_class": "temperature"})
    fake.areas = [{"area_id": "cucina", "name": "Cucina"}, {"area_id": "salotto", "name": "Salotto"}]
    fake.labels = [{"label_id": "mia", "name": "Mia"}]
    fake.entity_registry = [
        {"entity_id": "binary_sensor.lavastoviglie_porta", "area_id": "cucina", "labels": ["mia"]},
        {"entity_id": "light.salotto", "area_id": "salotto", "labels": []}]
    with client(env) as c:
        h = pair(c)
        url = "/api/sentinel/entities/binary_sensor.lavastoviglie_porta/ignore"
        assert c.put(url, json={"ignored": True}, headers=h).status_code == 204
        lid = next(lab["label_id"] for lab in fake.labels if lab["name"] == "Sentinel: ignora")
        assert fake.entity_registry[0]["labels"] == ["mia", lid]
        # the cache sees it at once, before any registry refresh
        assert "Sentinel: ignora" in c.app.state.sentinel._registry["binary_sensor.lavastoviglie_porta"].labels
        assert c.get("/api/sentinel/entities", headers=h).json() == [
            {"entity_id": "binary_sensor.lavastoviglie_porta", "name": "Porta lavastoviglie", "area": "Cucina",
             "domain": "binary_sensor", "device_class": "door", "ignored": True},
            {"entity_id": "light.salotto", "name": "Luce salotto", "area": "Salotto",
             "domain": "light", "device_class": None, "ignored": False}]  # light.ingresso: no registry entry
        assert c.put(url, json={"ignored": False}, headers=h).status_code == 204
        assert fake.entity_registry[0]["labels"] == ["mia"]
        assert "Sentinel: ignora" not in c.app.state.sentinel._registry["binary_sensor.lavastoviglie_porta"].labels
        assert c.put("/api/sentinel/entities/light.nope/ignore", json={"ignored": True},
                     headers=h).status_code == 404
        assert c.put("/api/sentinel/entities/light.ingresso/ignore", json={"ignored": True},
                     headers=h).status_code == 404  # no registry entry: HA cannot label it


# --- outgoing call ("Chiama casa") ------------------------------------------

def test_outgoing_requires_device_auth(env):
    with client(env) as c:
        assert c.post("/api/calls/outgoing", json={}).status_code == 401


def test_outgoing_call_no_push_connects_and_is_listed(env):
    prompts = []

    def factory(profile, settings, prompt):
        prompts.append(prompt)
        return FakeRealtimeLLM(goodbye)

    env.pusher, env.llm_factory = None, factory  # no push needed, nor an FCM token
    with client(env) as c:
        h = pair(c, fcm=None)
        r = c.post("/api/calls/outgoing", json={}, headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"call_id", "call_token", "title", "persona_id", "level", "ts"}
        assert body["title"] == "Chiamata di Dario"
        call = get_call(c, h, body["call_id"])
        assert call["status"] == "ringing" and "di sua iniziativa" in call["context"]
        with c.websocket_connect(f"/ws/call/{body['call_id']}?token={body['call_token']}") as ws:
            msgs, _ = read_until_close(ws)
            wait_status(c, h, body["call_id"], "completed")
        assert msgs[0]["type"] == "ready"
        assert "Dario sta chiamando casa" in prompts[0] and "di sua iniziativa" in prompts[0]
        listed = c.get("/api/calls", headers=h).json()
        assert [x["call_id"] for x in listed] == [body["call_id"]]


def test_outgoing_sends_no_push(env):
    with client(env) as c:
        h = pair(c)
        assert c.post("/api/calls/outgoing", json={}, headers=h).status_code == 200
        assert env.pusher.sent == []


def test_outgoing_busy_409(env):
    with client(env) as c:
        h = pair(c)
        start(c, h, env)
        r = c.post("/api/calls/outgoing", json={}, headers=h)
        assert r.status_code == 409 and r.json() == {"detail": "busy"}


def test_outgoing_unusable_profile_503(env):
    with client(env) as c:
        h = pair(c)
        r = c.post("/api/calls/outgoing", json={"voice_profile": "gem"}, headers=h)
        assert r.status_code == 503 and r.json() == {"detail": "ai_unavailable"}
        assert c.get("/api/calls", headers=h).json() == []
        assert c.post("/api/calls/outgoing", json={"voice_profile": "nope"}, headers=h).status_code == 422


def test_outgoing_never_connected_frees_slot(env, monkeypatch):
    from hacall import calls
    monkeypatch.setattr(calls, "OUTGOING_CONNECT_TIMEOUT", 0.1)
    with client(env) as c:
        h = pair(c)
        call_id = c.post("/api/calls/outgoing", json={}, headers=h).json()["call_id"]
        wait_status(c, h, call_id, "no_answer")
        assert c.post("/api/calls/outgoing", json={}, headers=h).status_code == 200
