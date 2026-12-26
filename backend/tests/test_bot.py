"""Bot wiring tests: a scripted fake realtime LLM (test-only) drives the real Pipecat pipeline."""
import asyncio
import contextlib
import json
import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketState
from pipecat.frames.frames import (
    InputAudioRawFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    TTSAudioRawFrame,
    TTSTextFrame,
)
from pipecat.frames.frames import TranscriptionFrame
from pipecat.processors.aggregators.llm_response_universal import (
    LLMAssistantAggregator,
    LLMUserAggregator,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.websocket.fastapi import FastAPIWebsocketInputTransport, FastAPIWebsocketOutputTransport
from pipecat.utils.time import time_now_iso8601

from pipecat.tests.utils import run_test

from tests.fake_llm import FakeRealtimeLLM
from hacall import bot, voice
from hacall.calls import CallService
from hacall.requests import CallRequest
from hacall.bot import Deps, _AppInput, _TranscriptTap, _TurnLedger, actions_note, build_system_prompt, prompt_states, run_call
from hacall.confirm_audio import TurnAudioRecorder
from hacall.settings import Settings, VoiceProfile
from hacall.store import CallRecord, Persona
from hacall.tools import AllowedAction, CallScope, ConfirmationGate
from hacall.voice import Cascaded, build_llm

UP = FrameDirection.UPSTREAM


class FakeStore:
    def __init__(self, personas=()):
        self.personas = {p.id: p for p in personas}
        self.transcripts = []
        self.actions = []
        self.calls = {}

    async def get_persona(self, persona_id):
        return self.personas.get(persona_id)

    async def default_persona(self):
        return next((p for p in self.personas.values() if p.is_default), None)

    async def add_transcript(self, call_id, role, text):
        self.transcripts.append((call_id, role, text))

    async def add_action(self, call_id, service, entity_id, status, message):
        self.actions.append((call_id, service, entity_id, status))

    async def get_call(self, call_id):
        return self.calls.get(call_id)

    async def update_call(self, call_id, **f):
        for k, v in f.items():
            setattr(self.calls[call_id], k, v)


class FakeHA:
    def __init__(self):
        self.calls = []

    def get_state(self, entity_id):
        return {"entity_id": entity_id, "state": "locked", "attributes": {}}

    def all_states(self):
        return [self.get_state("lock.porta")]

    async def command(self, msg):
        return {}

    async def exposed_entities(self):
        return None

    async def call_service(self, domain, service, data):
        self.calls.append((domain, service, data))


def make_settings():
    return Settings(public_url="https://x", pairing_code="12345678", openai_api_key="sk-test",
                    voice_profiles=[VoiceProfile(name="std", type="openai_realtime")],
                    default_voice_profile="std", ha_url="ws://ha", ha_token="t")


def make_call():
    return CallRecord(call_id="c1", title="Porta aperta", context="La porta è aperta da 10 minuti",
                      persona_id=None, voice_profile=None, status="ringing", call_token_hash="h",
                      token_expires_at=0, token_used=True, created_at=0, answered_at=None,
                      ended_at=None, end_reason=None)


SCOPE = CallScope(entities=["lock.porta"], allowed_actions=[AllowedAction("lock.unlock", "lock.porta")])


def run(script=None, factory=None, client_steps=None, scope=SCOPE, idle=300.0, ready=15.0, ready_fb=8.0,
        settings=None, transcriber_factory=None, wrap=None, call=None, ha=None, on_deps=None):
    """Run one call over a TestClient WebSocket; returns (messages, end_reason, llm, deps).

    `wrap(llm)` turns the scripted LLM into the stack the factory returns (e.g. a Cascaded).
    """
    llm = FakeRealtimeLLM(script)
    deps = Deps(settings=settings or make_settings(), store=FakeStore(), ha=ha or FakeHA(), pusher=None,
                llm_factory=factory or (lambda profile, settings, prompt: wrap(llm) if wrap else llm),
                idle_timeout_secs=idle, ready_timeout_secs=ready, ready_timeout_with_fallback_secs=ready_fb)
    if transcriber_factory:
        deps.transcriber_factory = transcriber_factory
    if on_deps:
        on_deps(deps)
    reasons = []
    done = threading.Event()
    app = FastAPI()

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        try:
            reasons.append(await run_call(websocket, call or make_call(), deps, scope))
        finally:
            done.set()

    msgs = []
    with TestClient(app) as client, client.websocket_connect("/ws") as ws_:
        gone = client_steps(ws_, msgs) if client_steps else False
        while not gone:
            m = ws_.receive()
            if m["type"] == "websocket.close":
                break
            if m.get("text"):
                msgs.append(json.loads(m["text"]))
        assert done.wait(10), "run_call did not return"  # exiting cancels a still-running app
    return msgs, reasons[0], llm, deps


def test_system_prompt_contains_persona_and_context():
    persona = Persona(id="p", name="Ufficiale", ai_name="Jarvis", tone="formale",
                      voice_profile=None, is_default=True)
    prompt = build_system_prompt(persona, "Porta aperta", "La porta è aperta da 10 minuti",
                                 [{"entity_id": "lock.porta", "state": "unlocked", "attributes": {}}],
                                 datetime(2026, 11, 24, 18, 30))
    for s in ("Jarvis", "formale", "Porta aperta", "La porta è aperta da 10 minuti",
              "lock.porta", "unlocked", "end_call", "24/11/2026 18:30",
              "c'è altro che puoi fare"):
        assert s in prompt


def test_build_llm_configures_realtime_session():
    profile = VoiceProfile(name="std", type="openai_realtime", model="gpt-realtime", voice="cedar")
    llm = build_llm(profile, make_settings(), "Sei Jarvis")
    sp = llm._settings.session_properties
    assert llm._settings.model == "gpt-realtime"
    assert llm._settings.system_instruction == "Sei Jarvis"
    assert sp.audio.output.voice == "cedar"
    assert sp.audio.input.transcription is not None
    assert sp.audio.input.turn_detection is False


def test_build_llm_rejects_unknown_type():
    profile = VoiceProfile.model_construct(name="x", type="gemini_live", model="m", voice="v")
    with pytest.raises(ValueError):
        build_llm(profile, make_settings(), "p")


def hang_up(reason="user"):
    def steps(ws_, msgs):
        msgs.append(ws_.receive_json())
        ws_.send_json({"type": "hangup", "reason": reason})
    return steps


def test_ready_sent_first():
    msgs, reason, _, _ = run(client_steps=hang_up())
    assert msgs[0] == {"type": "ready", "call_id": "c1", "in_sample_rate": 16000, "out_sample_rate": 24000}
    assert reason == "user"


def test_hangup_from_app_ends_with_reason():
    msgs, reason, _, _ = run(client_steps=hang_up("no_answer"))
    assert reason == "no_answer"


def test_client_disconnect_is_dropped():
    def steps(ws_, msgs):
        msgs.append(ws_.receive_json())
        ws_.close()
        return True  # the client is gone, nothing more to read

    _, reason, _, _ = run(client_steps=steps)
    assert reason == "dropped"


def test_bot_start_failure_hangs_up():
    def boom(profile, settings, prompt):
        raise RuntimeError("401 invalid api key")

    msgs, reason, _, _ = run(factory=boom)
    assert msgs == [{"type": "hangup", "reason": "ai_unavailable"}]
    assert reason == "failed"


def test_llm_error_frame_hangs_up():
    async def script(llm):
        await llm.push_error("Error: quota exceeded")

    msgs, reason, _, _ = run(script)
    assert msgs[-1] == {"type": "hangup", "reason": "ai_unavailable"}
    assert reason == "failed"


def test_user_turn_feeds_gate_and_transcript():
    async def script(llm):
        await llm.user_turn()
        await llm.audio_item("i1")
        await llm.transcript("i1", "apri la porta")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await llm.user_turn()
        await llm.audio_item("i2")
        await llm.transcript("i2", "sì")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    msgs, reason, llm, deps = run(script)
    assert [r["status"] for r in llm.results[:2]] == ["needs_confirmation", "executed"]
    assert deps.ha.calls == [("lock", "unlock", {"entity_id": "lock.porta"})]
    assert {"type": "transcript", "role": "user", "text": "apri la porta", "final": True} in msgs
    assert {"type": "transcript", "role": "user", "text": "sì", "final": True} in msgs
    assert {"type": "action", "status": "executed", "service": "lock.unlock",
            "entity_id": "lock.porta", "message": "Eseguito"} in msgs
    assert ("c1", "user", "sì") in deps.store.transcripts
    assert ("c1", "lock.unlock", "lock.porta", "executed") in deps.store.actions
    assert msgs[-1] == {"type": "hangup", "reason": "completed"}
    assert reason == "completed"


def test_delayed_pre_request_transcript_never_confirms():
    # The command's own "sì" lands after the next turn started, and after that turn's
    # transcript: arrival order would pair it with the post-request turn and confirm.
    async def script(llm):
        await llm.user_turn()                      # A: "sì, apri la porta" (transcript delayed)
        await llm.audio_item("iA")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await llm.user_turn()                      # B: after the request
        await llm.audio_item("iB")
        await llm.transcript("iB", "aspetta")
        await llm.transcript("iA", "sì, apri la porta")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    msgs, reason, llm, deps = run(script)
    assert llm.results[1] == {"status": "rejected", "reason": "not_confirmed"}
    assert deps.ha.calls == []


def test_split_transcript_segments_merge_into_one_turn():
    # Turn 1 answers in two segments while it waits behind turn 0: both count, as one turn.
    async def script(llm):
        await llm.user_turn()                      # 0: before the request, transcript late
        await llm.audio_item("i0")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await llm.user_turn()                      # 1: the deciding turn
        await llm.audio_item("i1")
        await llm.transcript("i1", "sì")
        await llm.transcript("i1", "no, aspetta")
        await llm.transcript("i0", "apri la porta")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    _, _, llm, deps = run(script)
    assert llm.results[1] == {"status": "rejected", "reason": "not_confirmed"}
    assert deps.ha.calls == []


def test_end_call_waits_for_assistant_turn():
    async def script(llm):
        await llm.push_frame(LLMFullResponseStartFrame())
        await llm.push_frame(TTSTextFrame("Ciao Dario, a presto", text_type="sentence"))
        ending = asyncio.create_task(llm.call("end_call"))
        await asyncio.sleep(0.2)  # end_call is now waiting on the open assistant turn
        await llm.push_frame(LLMFullResponseEndFrame())
        await ending

    msgs, reason, _, deps = run(script)
    i = msgs.index({"type": "transcript", "role": "assistant", "text": "Ciao Dario, a presto", "final": True})
    assert msgs[i + 1:] == [{"type": "hangup", "reason": "completed"}]
    assert ("c1", "assistant", "Ciao Dario, a presto") in deps.store.transcripts
    assert reason == "completed"


def test_system_prompt_without_persona_reads_well():
    prompt = build_system_prompt(None, "Porta aperta", "", [], datetime(2026, 11, 24, 18, 30))
    assert prompt.startswith("Sei l'assistente vocale di Home Assistant.")


def test_system_prompt_acts_only_on_explicit_request():
    prompt = build_system_prompt(None, "Casa vuota", "", [], datetime(2026, 11, 24, 18, 30))
    assert ("- Esegui un'azione solo quando Dario te la chiede esplicitamente. Se chiede solo informazioni, "
            "rispondi senza fare nulla. Puoi proporre un'azione, ma poi aspetta il suo sì.") in prompt


def test_setup_failure_after_factory_hangs_up():
    bad = CallScope(entities=[], allowed_actions=[AllowedAction("lock.unlock", "lock.porta", {"area_id": "x"})])
    msgs, reason, _, _ = run(scope=bad)
    assert msgs == [{"type": "hangup", "reason": "ai_unavailable"}]
    assert reason == "failed"


def test_idle_timeout_sends_hangup():
    msgs, reason, _, _ = run(idle=0.5)
    assert msgs[-1] == {"type": "hangup", "reason": "timeout"}
    assert reason == "timeout"


def test_surplus_item_poisons_ledger():
    # Two items for one turn (e.g. one OpenAI committed on its own): the surplus must never
    # carry the pre-request "sì" onto the post-request turn.
    async def script(llm):
        await llm.user_turn()
        await llm.audio_item("i1")
        await llm.audio_item("i2")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await llm.user_turn()
        await llm.transcript("i1", "apri la porta")
        await llm.transcript("i2", "sì")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    _, _, llm, deps = run(script)
    assert llm.results[1]["status"] == "rejected"
    assert deps.ha.calls == []


async def test_audio_before_ready_is_dropped():
    audio = InputAudioRawFrame(audio=bytes(640), sample_rate=16000, num_channels=1)

    async def hangup(_reason):
        pass

    gate = _AppInput(hangup)
    down, _ = await run_test(gate, frames_to_send=[audio], expected_down_frames=[])
    gate.ready = True
    down, _ = await run_test(gate, frames_to_send=[audio], expected_down_frames=[InputAudioRawFrame])


def test_audio_reaches_llm_once_ai_has_spoken():
    async def script(llm):
        await llm.say("Ciao Dario")
        await llm._until(lambda: llm.audio_frames > 0)
        await llm.call("end_call")

    def steps(ws_, msgs):
        while (m := ws_.receive_json())["type"] != "transcript":  # the AI's first turn is over
            msgs.append(m)
        msgs.append(m)
        ws_.send_bytes(bytes(640))

    msgs, reason, llm, _ = run(script, client_steps=steps)
    assert llm.audio_frames > 0
    assert reason == "completed"


def test_ready_timeout_hangs_up():
    # The AI never starts its first turn: hang up early instead of minutes of silence.
    msgs, reason, _, _ = run(ready=0.3)
    assert msgs[-1] == {"type": "hangup", "reason": "ai_unavailable"}
    assert reason == "failed"


def test_poison_logged_once(caplog):
    gate = SimpleNamespace(on_user_started_speaking=lambda: None, on_user_turn=lambda text: None)
    ledger = _TurnLedger(gate)
    for i in range(3):
        ledger.item_added(f"i{i}")  # no started turn: each one is surplus
    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 1


def _st(eid, state="on", name=None):
    return {"entity_id": eid, "state": state, "attributes": {"friendly_name": name} if name else {}}


def test_prompt_states_scope_readable_and_service_domains():
    states = [_st("sensor.t"), _st("light.a"), _st("cover.g"), _st("lock.porta"), _st("camera.x")]
    settings = make_settings().model_copy(update={"readable_domains": ["light"],
                                                  "allowed_services": ["cover.open_cover"]})
    got = [s["entity_id"] for s in prompt_states(states, settings, SCOPE)]
    assert got[0] == "lock.porta"  # scope first
    assert sorted(got) == ["cover.g", "light.a", "lock.porta"]


def test_prompt_states_capped_at_500():
    states = [_st(f"light.l{i}") for i in range(600)]
    settings = make_settings().model_copy(update={"readable_domains": ["light"]})
    assert len(prompt_states(states, settings, CallScope(entities=[], allowed_actions=[]))) == 500


def test_prompt_states_uses_assist_exposed_entities_whatever_their_domain():
    states = [_st("switch.studio"), _st("light.a"), _st("lock.porta"), _st("sensor.t")]
    got = [s["entity_id"] for s in prompt_states(states, make_settings(), SCOPE, {"switch.studio", "light.a"})]
    assert got == ["lock.porta", "switch.studio", "light.a"]  # scope first, then exposed only


def test_prompt_states_actionable_before_many_sensors():
    states = [_st(f"sensor.s{i}") for i in range(200)] + [_st("light.studio")]
    settings = make_settings().model_copy(update={"readable_domains": ["sensor"],
                                                  "allowed_services": ["light.turn_off"]})
    got = [s["entity_id"] for s in prompt_states(states, settings, CallScope(entities=[], allowed_actions=[]))]
    assert got[0] == "light.studio" and len(got) == 201


def test_prompt_lists_entities_with_name_and_forbids_suggesting_answer():
    prompt = build_system_prompt(None, "Porta aperta", "", [_st("cover.garage", "closed", "Garage")],
                                 datetime(2026, 11, 24, 18, 30))
    assert "- cover.garage — Garage — closed" in prompt
    assert "Confermi?" in prompt and "dimmi sì" in prompt


def _prompt(states, **kw):
    return build_system_prompt(None, "Finestra aperta", "", states, datetime(2026, 12, 22, 9, 0), **kw)


def test_prompt_tells_climatizzatori_from_termosifoni():
    ac, rad = _st("climate.gree", "heat", "Gree"), _st("climate.termo", "heat", "Termo")
    ac["attributes"]["hvac_modes"], rad["attributes"]["hvac_modes"] = ["off", "cool", "heat"], ["off", "heat"]
    prompt = _prompt([ac, rad, _st("light.a", "on", "Luce")])
    assert "- climate.gree — Gree — heat — climatizzatore\n" in prompt
    assert "- climate.termo — Termo — heat — termosifone\n" in prompt
    assert "- light.a — Luce — on\n" in prompt
    assert "agisci sul climatizzatore, non sul termosifone" in prompt
    assert "non sono in uso" not in prompt
    assert "i termosifoni non sono in uso" in _prompt([ac, rad], radiators_off=True)


def test_prompt_lists_actions_of_the_call():
    act = AllowedAction("climate.turn_off", "climate.gree")
    prompt = _prompt([], actions=[act, act])
    assert prompt.count("climate.turn_off su climate.gree") == 1
    assert "solo se Dario te lo chiede esplicitamente" in prompt


def test_prompt_without_climates_or_actions_adds_nothing():
    prompt = _prompt([_st("light.a")], radiators_off=True)
    assert "climatizzator" not in prompt and "termosifon" not in prompt and "Azioni di questa chiamata" not in prompt


def test_run_call_prompt_has_radiators_off_and_scope_actions():
    prompts = []

    class ClimateHA(FakeHA):
        season = "Freddo"

        def get_state(self, entity_id):
            if entity_id == "input_select.stato_clima":
                return {"entity_id": entity_id, "state": self.season, "attributes": {}}
            return {"entity_id": entity_id, "state": "heat", "attributes": {"hvac_modes": ["cool", "heat"]}}

        def all_states(self):
            return [self.get_state("climate.gree")]

    def capture(profile, settings, prompt):
        prompts.append(prompt)
        raise RuntimeError("stop here")

    ha = ClimateHA()
    scope = CallScope(entities=["climate.gree"], allowed_actions=[AllowedAction("climate.turn_off", "climate.gree")])
    run(factory=capture, scope=scope, ha=ha)
    ha.season = "Caldo"
    run(factory=capture, scope=scope, ha=ha)
    assert "climate.turn_off su climate.gree" in prompts[0]
    assert "i termosifoni non sono in uso" in prompts[0] and "i termosifoni non sono in uso" not in prompts[1]


def test_run_call_title_alone_does_not_make_an_outgoing_call():
    """An HA request may be titled like an outgoing call: only the scope flag counts."""
    prompts = []

    def capture(profile, settings, prompt):
        prompts.append(prompt)
        raise RuntimeError("stop here")

    call = make_call()
    call.title = "Chiamata di Dario"
    run(factory=capture, call=call)
    run(factory=capture, scope=CallScope(entities=[], allowed_actions=[], outgoing=True))
    assert "Dario sta chiamando casa" not in prompts[0]
    assert "Dario sta chiamando casa" in prompts[1]


def test_run_call_prompt_lists_ha_entities():
    prompts = []

    def capture(profile, settings, prompt):
        prompts.append(prompt)
        raise RuntimeError("stop here")

    run(factory=capture)
    assert "- lock.porta — lock.porta — locked" in prompts[0]


def gemini_settings():
    return Settings(pairing_code="12345678", google_api_key="g-test",
                    voice_profiles=[VoiceProfile(name="gemini", type="gemini_live")],
                    default_voice_profile="gemini", ha_url="ws://ha", ha_token="t")


class ScriptedTranscriber:
    """Hears `heard` in order, one entry per transcribed turn (test-only)."""

    def __init__(self, *heard):
        self.heard = list(heard)
        self.calls = 0
        self.audio = []

    async def transcribe(self, pcm16_16k):
        self.calls += 1
        self.audio.append(pcm16_16k)
        return self.heard.pop(0) if pcm16_16k else ""  # like the real ones: no audio, no text


SPEECH = b"\x01\x00" * 320  # 20 ms at 16 kHz; far below Silero's threshold, so no VAD turn


def speak_after_actions(ws_, msgs):
    """Client: one audio frame after each action message, so the next turn's pre-roll holds it."""
    while (m := ws_.receive())["type"] != "websocket.close":
        if m.get("text"):
            msgs.append(json.loads(m["text"]))
            if msgs[-1]["type"] == "action":
                ws_.send_bytes(SPEECH)
    return True


async def answer_turn(llm):
    """The answer: once the client's audio (sent on the request) has passed the recorder."""
    await llm._until(lambda: llm.audio_frames > 0)
    await llm.user_turn()


async def provider_says(llm, text):
    """A Gemini-style input transcript: no item id, not tied to any turn."""
    await llm.push_frame(TranscriptionFrame(text, "", time_now_iso8601()), UP)


def test_gemini_critical_action_confirmed_by_spoken_si():
    async def script(llm):
        await llm.say("Ciao Dario")                # the AI has spoken: app audio now flows
        await llm.user_turn()                      # the command: no request yet, never transcribed
        await provider_says(llm, "apri la porta")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await answer_turn(llm)
        await provider_says(llm, "sì")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    t = ScriptedTranscriber("sì")
    msgs, reason, llm, deps = run(script, settings=gemini_settings(), transcriber_factory=lambda p, s: t,
                                  client_steps=speak_after_actions)
    assert [r["status"] for r in llm.results[:2]] == ["needs_confirmation", "executed"]
    assert deps.ha.calls == [("lock", "unlock", {"entity_id": "lock.porta"})]
    assert t.audio == [SPEECH]  # the answer turn's own audio, through the real pipeline
    assert {"type": "transcript", "role": "user", "text": "sì", "final": True} in msgs
    assert ("c1", "user", "apri la porta") in deps.store.transcripts
    assert reason == "completed"


def test_gemini_provider_transcript_never_reaches_gate(monkeypatch):
    monkeypatch.setattr(bot, "AUDIO_CONFIRM_TIMEOUT", 0.3)

    async def no_answer_turn(llm):           # provider "sì", but no turn after the request
        await llm.user_turn()
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await provider_says(llm, "sì")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    async def answer_heard_as_no(llm):       # provider "sì", the turn's own audio says "no"
        await llm.say("Ciao Dario")
        await llm.user_turn()
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await answer_turn(llm)
        await provider_says(llm, "sì")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    for script, t in ((no_answer_turn, ScriptedTranscriber()), (answer_heard_as_no, ScriptedTranscriber("no"))):
        msgs, _, llm, deps = run(script, settings=gemini_settings(), transcriber_factory=lambda p, s: t,
                                 client_steps=speak_after_actions)
        assert llm.results[1]["status"] == "rejected"  # "no" already dropped the request: no_pending
        assert deps.ha.calls == []
        assert t.heard == []  # "no" was heard from real turn audio
        assert {"type": "transcript", "role": "user", "text": "sì", "final": True} in msgs


def test_gemini_transcriber_unavailable_fails_call():
    def boom(profile, settings):
        raise ValueError("no confirmation transcriber")

    msgs, reason, _, _ = run(settings=gemini_settings(), transcriber_factory=boom)
    assert msgs == [{"type": "hangup", "reason": "ai_unavailable"}]
    assert reason == "failed"


async def test_feeder_crash_is_logged(caplog):
    async def crash():
        raise RuntimeError("boom")

    task = asyncio.create_task(crash())
    task.add_done_callback(bot._log_feeder_crash)
    with pytest.raises(RuntimeError):
        await task
    await asyncio.sleep(0)  # done callbacks run on the next loop step
    assert any(r.levelname == "ERROR" and "feeder" in r.getMessage() for r in caplog.records)


class PassThrough(FrameProcessor):
    """Stands in for a cascaded STT or TTS service (test-only): passes every frame on."""

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


class FakeSTT(PassThrough):
    async def says(self, text):
        """A final STT transcript, pushed downstream into the user aggregator like a real STT."""
        await self.push_frame(TranscriptionFrame(text, "", time_now_iso8601()))


def cascaded_settings(**kw):
    profile = VoiceProfile(name="c", type="cascaded", stt="deepgram", llm="anthropic", tts="elevenlabs", **kw)
    return Settings(pairing_code="12345678", google_api_key="g-test", deepgram_api_key="d",
                    anthropic_api_key="a", elevenlabs_api_key="e", voice_profiles=[profile],
                    default_voice_profile="c", ha_url="ws://ha", ha_token="t")


def test_cascaded_pipeline_order(monkeypatch):
    processors, contexts = [], []

    class RecordingPipeline(bot.Pipeline):
        def __init__(self, procs, **kw):
            processors.extend(procs)
            super().__init__(procs, **kw)

    monkeypatch.setattr(bot, "Pipeline", RecordingPipeline)

    async def script(llm):
        contexts.append([dict(m) for m in processors[5].messages])  # what the first LLM run sees
        await llm.say("Ciao Dario")
        await llm.call("end_call")

    stt, tts = FakeSTT(), PassThrough()
    msgs, reason, llm, _ = run(script, settings=cascaded_settings(), transcriber_factory=lambda p, s: ScriptedTranscriber(),
                               wrap=lambda llm: Cascaded(stt, llm, tts))
    assert [type(p) for p in processors] == [
        FastAPIWebsocketInputTransport, _AppInput, TurnAudioRecorder, FakeSTT, _TranscriptTap,
        LLMUserAggregator, FakeRealtimeLLM, PassThrough, FastAPIWebsocketOutputTransport,
        LLMAssistantAggregator]
    assert (processors[3], processors[6], processors[7]) == (stt, llm, tts)
    assert {"call_service", "end_call"} <= set(llm.functions)  # HA tools on the text LLM
    assert contexts == [[{"role": "user", "content": bot.CALL_ANSWERED}]]  # the AI speaks first
    assert msgs[0]["type"] == "ready" and reason == "completed"


def test_cascaded_llm_unreachable_fails_fast(monkeypatch):
    probed = []

    async def unreachable(base_url):
        probed.append(base_url)
        raise ConnectionError("connection refused")

    monkeypatch.setattr(voice, "probe_llm", unreachable)
    settings = cascaded_settings()
    settings.voice_profiles[0].llm, settings.voice_profiles[0].llm_base_url = "openai_compatible", "http://ollama:11434/v1"
    msgs, reason, llm, _ = run(settings=settings, transcriber_factory=lambda p, s: ScriptedTranscriber(),
                               wrap=lambda llm: Cascaded(FakeSTT(), llm, PassThrough()))
    assert probed == ["http://ollama:11434/v1"]
    assert msgs == [{"type": "hangup", "reason": "ai_unavailable"}]  # before "ready"
    assert reason == "failed"


def test_cascaded_without_base_url_is_not_probed(monkeypatch):
    async def never(base_url):
        raise AssertionError("probed")

    monkeypatch.setattr(voice, "probe_llm", never)

    async def script(llm):
        await llm.call("end_call")

    _, reason, _, _ = run(script, settings=cascaded_settings(), transcriber_factory=lambda p, s: ScriptedTranscriber(),
                          wrap=lambda llm: Cascaded(FakeSTT(), llm, PassThrough()))
    assert reason == "completed"


def test_cascaded_critical_action_uses_transcriber():
    stt = FakeSTT()

    async def script(llm):
        await llm.say("Ciao Dario")
        await llm.user_turn()                      # the command: no request yet, never transcribed
        await stt.says("apri la porta")
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await answer_turn(llm)
        await stt.says(heard_by_stt)
        await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    # The STT's text never decides: only the transcription of the answer turn's own audio.
    for heard_by_stt, heard_by_transcriber, executed in (("no", "sì", True), ("sì", "no", False)):
        t = ScriptedTranscriber(heard_by_transcriber)
        msgs, reason, llm, deps = run(script, settings=cascaded_settings(), transcriber_factory=lambda p, s: t,
                                      client_steps=speak_after_actions,
                                      wrap=lambda llm: Cascaded(stt, llm, PassThrough()))
        assert llm.results[0]["status"] == "needs_confirmation"
        assert (llm.results[1]["status"] == "executed") is executed
        assert deps.ha.calls == ([("lock", "unlock", {"entity_id": "lock.porta"})] if executed else [])
        assert t.audio == [SPEECH]
        assert {"type": "transcript", "role": "user", "text": heard_by_stt, "final": True} in msgs
        assert ("c1", "user", "apri la porta") in deps.store.transcripts
        assert {"type": "clear"} in msgs  # user speech interrupts the AI's audio
        assert reason == "completed"
        stt = FakeSTT()


def run_with_tts_error(error_kw, ai="audio"):
    """A cascaded call whose TTS reports one error; returns (messages, end_reason).

    ai: what the AI has done before the error: "audio" (its voice was played), "text" (its turn
    started but no audio reached the app) or None (nothing yet).
    """
    tts = PassThrough()

    async def script(llm):
        if ai:
            await llm.say("Ciao Dario")
            # App audio passes only once the AI's turn has started (same handler as first_turn).
            await llm._until(lambda: llm.audio_frames > 0)
        if ai == "audio":
            await llm.push_frame(TTSAudioRawFrame(audio=bytes(4800), sample_rate=24000, num_channels=1))
            # The output's BotStartedSpeakingFrame went upstream ahead of the error, on the same path.
            await llm._until(lambda: llm.bot_started > 0)
        await tts.push_error("Error: TTS request failed (status 429)", **error_kw)
        await llm.say("Ecco")
        await llm.call("end_call")

    def speak_after_first_transcript(ws_, msgs):
        while (m := ws_.receive())["type"] != "websocket.close":
            if m.get("text"):
                msgs.append(json.loads(m["text"]))
                if [x["type"] for x in msgs].count("transcript") == 1 and msgs[-1]["type"] == "transcript":
                    ws_.send_bytes(SPEECH)
        return True

    msgs, reason, _, _ = run(script, settings=cascaded_settings(),
                             transcriber_factory=lambda p, s: ScriptedTranscriber(),
                             client_steps=speak_after_first_transcript,
                             wrap=lambda llm: Cascaded(FakeSTT(), llm, tts))
    return msgs, reason


def test_nonfatal_tts_error_after_first_turn_keeps_call():
    msgs, reason = run_with_tts_error({})  # one failed utterance: the service is still usable
    assert {"type": "hangup", "reason": "ai_unavailable"} not in msgs
    assert reason == "completed"


def test_fatal_or_unusable_error_ends_call():
    # Pipecat's replacement for the deprecated fatal=True (which also cancels the pipeline itself).
    msgs, reason = run_with_tts_error({"force_treat_as_permanent": True})
    assert {"type": "hangup", "reason": "ai_unavailable"} in msgs
    assert reason == "failed"


def test_error_before_first_turn_ends_call():
    for ai in (None, "text"):  # "text": the turn started, but the TTS never produced audio
        msgs, reason = run_with_tts_error({}, ai=ai)
        assert {"type": "hangup", "reason": "ai_unavailable"} in msgs, ai
        assert reason == "failed", ai


# --- fallback voice profile ---------------------------------------------------

def fallback_settings(fallback="std", openai_key="sk-test"):
    return Settings(pairing_code="12345678", google_api_key="g-test", openai_api_key=openai_key,
                    voice_profiles=[VoiceProfile(name="gem", type="gemini_live"),
                                    VoiceProfile(name="std", type="openai_realtime")],
                    default_voice_profile="gem", fallback_voice_profile=fallback, ha_url="ws://ha", ha_token="t")


def by_profile(scripts):
    """Factory: one scripted LLM per profile name (a None script raises like a refused key)."""
    built = []

    def factory(profile, settings, prompt):
        built.append(profile.name)
        if scripts[profile.name] is None:
            raise RuntimeError(f"{profile.name} unavailable")
        return FakeRealtimeLLM(scripts[profile.name])

    return factory, built


async def quota_error(llm):
    await llm.push_error("Error: 429 RESOURCE_EXHAUSTED quota exceeded")


async def greet_and_end(llm):
    await llm.say("Ciao Dario")
    await llm.call("end_call")


def test_gemini_quota_error_uses_fallback(caplog):
    factory, built = by_profile({"gem": quota_error, "std": greet_and_end})
    call = make_call()
    with caplog.at_level("WARNING"):
        msgs, reason, _, _ = run(factory=factory, settings=fallback_settings(), call=call,
                                 transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["gem", "std"]
    assert [m["type"] for m in msgs].count("ready") == 1 and msgs[0]["type"] == "ready"
    assert {"type": "hangup", "reason": "ai_unavailable"} not in msgs  # the app never saw the failure
    assert {"type": "transcript", "role": "assistant", "text": "Ciao Dario", "final": True} in msgs
    assert msgs[-1] == {"type": "hangup", "reason": "completed"}
    assert reason == "completed" and call.voice_profile == "std"
    warned = [r.getMessage() for r in caplog.records if r.levelname == "WARNING" and "fallback" in r.getMessage()]
    assert len(warned) == 1 and "'gem'" in warned[0] and "'std'" in warned[0]
    assert not any("g-test" in r.getMessage() or "sk-test" in r.getMessage() for r in caplog.records)


def test_build_failure_and_ready_timeout_use_fallback():
    for scripts in ({"gem": None, "std": greet_and_end},                        # factory refuses
                    {"gem": lambda llm: asyncio.sleep(0), "std": greet_and_end}):  # never speaks
        factory, built = by_profile(scripts)
        # With a fallback ready, the first attempt gets the shorter ready timeout, never the 60 s one.
        started = time.monotonic()
        msgs, reason, _, _ = run(factory=factory, settings=fallback_settings(), ready=60.0, ready_fb=0.5,
                                 transcriber_factory=lambda p, s: ScriptedTranscriber())
        assert time.monotonic() - started < 20
        assert built == ["gem", "std"]
        assert [m["type"] for m in msgs].count("ready") == 1 and msgs[0]["type"] == "ready"
        assert msgs[-1] == {"type": "hangup", "reason": "completed"} and reason == "completed"


def test_no_fallback_hangs_up_ai_unavailable():
    for fallback, openai_key in ((None, "sk-test"),   # none configured
                                 ("gem", "sk-test"),  # the profile that failed
                                 ("std", "")):        # unavailable: no openai key
        factory, built = by_profile({"gem": None, "std": greet_and_end})
        call = make_call()
        msgs, reason, _, _ = run(factory=factory, settings=fallback_settings(fallback, openai_key), call=call)
        assert built == ["gem"], fallback
        assert msgs == [{"type": "hangup", "reason": "ai_unavailable"}]
        assert reason == "failed" and call.voice_profile == "gem"


def test_unknown_fallback_profile_is_no_fallback():
    """Settings validates the name at load; a stale one must still not crash the call."""
    settings = fallback_settings()
    settings.fallback_voice_profile = "ghost"
    factory, built = by_profile({"gem": None})
    msgs, reason, _, _ = run(factory=factory, settings=settings)
    assert built == ["gem"]
    assert msgs == [{"type": "hangup", "reason": "ai_unavailable"}] and reason == "failed"


def test_fallback_used_only_once():
    for scripts in ({"gem": quota_error, "std": quota_error}, {"gem": None, "std": None}):
        factory, built = by_profile(scripts)
        msgs, reason, _, _ = run(factory=factory, settings=fallback_settings(),
                                 transcriber_factory=lambda p, s: ScriptedTranscriber())
        assert built == ["gem", "std"]
        assert [m["type"] for m in msgs].count("ready") <= 1
        assert msgs[-1] == {"type": "hangup", "reason": "ai_unavailable"}
        assert [m["type"] for m in msgs].count("hangup") == 1
        assert reason == "failed"


def test_ready_timeout_with_fallback_default_is_shorter():
    deps = Deps(settings=fallback_settings(), store=FakeStore(), ha=FakeHA(), pusher=None)
    assert (deps.ready_timeout_with_fallback_secs, deps.ready_timeout_secs) == (8.0, 15.0)


def test_error_after_ai_spoke_has_no_fallback():
    async def speak_then_fail(llm):
        await llm.say("Ciao Dario")
        await llm.push_frame(TTSAudioRawFrame(audio=bytes(4800), sample_rate=24000, num_channels=1))
        await llm._until(lambda: llm.bot_started > 0)  # the app has heard the AI
        await llm.push_error("Error: connection lost")

    factory, built = by_profile({"gem": speak_then_fail, "std": greet_and_end})
    msgs, reason, _, _ = run(factory=factory, settings=fallback_settings(),
                             transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["gem"]
    assert msgs[-1] == {"type": "hangup", "reason": "ai_unavailable"} and reason == "failed"


def test_fallback_keeps_app_mute(monkeypatch):
    apps = []

    class RecordingAppInput(bot._AppInput):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            apps.append(self)

    monkeypatch.setattr(bot, "_AppInput", RecordingAppInput)

    async def fail_after_mute(llm):
        async with asyncio.timeout(5):
            while not apps[0].muted:
                await asyncio.sleep(0.01)
        await quota_error(llm)

    muted_on_fallback = []

    async def check_then_end(llm):
        muted_on_fallback.append(apps[1].muted)
        await greet_and_end(llm)

    def steps(ws_, msgs):
        msgs.append(ws_.receive_json())
        ws_.send_json({"type": "mute", "muted": True})

    factory, built = by_profile({"gem": fail_after_mute, "std": check_then_end})
    msgs, reason, _, _ = run(factory=factory, settings=fallback_settings(), client_steps=steps,
                             transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["gem", "std"] and reason == "completed"
    assert muted_on_fallback == [True]  # the app's mute survives the switch of profile


def fallback_cascaded_settings():
    settings = cascaded_settings()
    settings.openai_api_key = "sk-test"
    settings.voice_profiles.append(VoiceProfile(name="std", type="openai_realtime"))
    settings.fallback_voice_profile = "std"
    return settings


async def fallback_greets(llm):
    await llm.say("Sono il riserva")
    await llm.call("end_call")


def test_tts_failing_before_audio_uses_fallback():
    tts = PassThrough()

    async def text_then_tts_error(llm):  # the turn started, but the TTS never produced audio
        await llm.say("Ciao Dario")
        await tts.push_error("Error: TTS request failed (status 401)")

    def factory(profile, settings, prompt):
        built.append(profile.name)
        if profile.name == "c":
            return Cascaded(FakeSTT(), FakeRealtimeLLM(text_then_tts_error), tts)
        return FakeRealtimeLLM(fallback_greets)

    built = []
    msgs, reason, _, deps = run(factory=factory, settings=fallback_cascaded_settings(),
                                transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["c", "std"] and reason == "completed"
    assert {"type": "hangup", "reason": "ai_unavailable"} not in msgs
    assert [m["text"] for m in msgs if m["type"] == "transcript"] == ["Sono il riserva"]
    assert [t for t in deps.store.transcripts if t[1] == "assistant"] == [("c1", "assistant", "Sono il riserva")]


def test_llm_probe_failure_uses_fallback(monkeypatch):
    async def unreachable(base_url):
        raise ConnectionError("connection refused")

    monkeypatch.setattr(voice, "probe_llm", unreachable)
    settings = fallback_cascaded_settings()
    settings.voice_profiles[0].llm, settings.voice_profiles[0].llm_base_url = "openai_compatible", "http://ollama:11434/v1"
    built = []

    def factory(profile, settings, prompt):
        built.append(profile.name)
        if profile.name == "c":
            return Cascaded(FakeSTT(), FakeRealtimeLLM(), PassThrough())
        return FakeRealtimeLLM(fallback_greets)

    msgs, reason, _, _ = run(factory=factory, settings=settings,
                             transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["c", "std"] and reason == "completed"
    assert msgs[0]["type"] == "ready" and [m["type"] for m in msgs].count("ready") == 1


def hold_teardown(monkeypatch, until):
    """Test-only: a failing attempt's teardown waits for `until()`, so app events land mid-switch."""
    real = bot.PipelineWorker.cancel

    async def cancel(self, *args, **kw):
        async with asyncio.timeout(5):
            while not until():
                await asyncio.sleep(0.01)
        await real(self, *args, **kw)

    monkeypatch.setattr(bot.PipelineWorker, "cancel", cancel)


def test_app_hangup_during_switch_ends_call(monkeypatch):
    failing, hangups = [], []

    tasks = []

    class HoldingAppInput(bot._AppInput):
        """Hands the app's hangup on only once the attempt has failed (without blocking the input)."""

        def __init__(self, on_hangup, **kw):
            async def later(reason):
                async with asyncio.timeout(5):
                    while not failing:
                        await asyncio.sleep(0.01)
                await on_hangup(reason)
                hangups.append(reason)

            async def held(reason):
                tasks.append(asyncio.create_task(later(reason)))

            super().__init__(held, **kw)

    monkeypatch.setattr(bot, "_AppInput", HoldingAppInput)
    hold_teardown(monkeypatch, lambda: failing.append(1) or hangups)
    factory, built = by_profile({"gem": quota_error, "std": greet_and_end})
    msgs, reason, _, _ = run(factory=factory, settings=fallback_settings(), client_steps=hang_up(),
                             transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert hangups == ["user"] and built == ["gem"]
    assert reason == "user" and [m["type"] for m in msgs] == ["ready"]


def test_app_disconnect_during_switch_is_dropped(monkeypatch):
    socks = []

    class RecordingSocket(bot._AttemptSocket):
        def __init__(self, websocket):
            super().__init__(websocket)
            socks.append(self)

    monkeypatch.setattr(bot, "_AttemptSocket", RecordingSocket)
    hold_teardown(monkeypatch, lambda: socks[0].client_state != WebSocketState.CONNECTED)

    async def fail_soon(llm):
        await asyncio.sleep(0.2)  # whichever comes first, the disconnect or the error, no fallback runs
        await quota_error(llm)

    def steps(ws_, msgs):
        msgs.append(ws_.receive_json())
        ws_.close()
        return True

    factory, built = by_profile({"gem": fail_soon, "std": greet_and_end})
    _, reason, _, _ = run(factory=factory, settings=fallback_settings(), client_steps=steps,
                          transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["gem"] and reason == "dropped"


LIGHT_SCOPE = CallScope(entities=["light.x"], allowed_actions=[AllowedAction("light.turn_on", "light.x")])


def test_executed_action_before_audio_blocks_fallback():
    tts = PassThrough()

    async def act_then_tts_error(llm):  # a non-critical action runs before the app hears the AI
        await llm.say("Accendo la luce")
        await llm.call("call_service", domain="light", service="turn_on", entity_id="light.x")
        await tts.push_error("Error: TTS request failed (status 401)")

    def factory(profile, settings, prompt):
        built.append(profile.name)
        if profile.name == "c":
            return Cascaded(FakeSTT(), FakeRealtimeLLM(act_then_tts_error), tts)
        return FakeRealtimeLLM(fallback_greets)

    built = []
    msgs, reason, llm, deps = run(factory=factory, settings=fallback_cascaded_settings(), scope=LIGHT_SCOPE,
                                  transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["c"]  # a fallback could run the action a second time
    assert deps.ha.calls == [("light", "turn_on", {"entity_id": "light.x"})]
    assert msgs[-1] == {"type": "hangup", "reason": "ai_unavailable"} and reason == "failed"


def test_text_without_audio_falls_back_on_ready_timeout():
    async def text_only(llm):  # the TTS stays silent and reports nothing
        await llm.say("Ciao Dario")

    def factory(profile, settings, prompt):
        built.append(profile.name)
        if profile.name == "c":
            return Cascaded(FakeSTT(), FakeRealtimeLLM(text_only), PassThrough())
        return FakeRealtimeLLM(fallback_greets)

    built = []
    msgs, reason, _, deps = run(factory=factory, settings=fallback_cascaded_settings(), ready=60.0, ready_fb=0.5,
                                transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["c", "std"] and reason == "completed"
    assert [m["text"] for m in msgs if m["type"] == "transcript"] == ["Sono il riserva"]
    assert [t for t in deps.store.transcripts if t[1] == "assistant"] == [("c1", "assistant", "Sono il riserva")]


class SlowHA(FakeHA):
    """HA that takes a while to answer a service call (test-only)."""

    async def call_service(self, domain, service, data):
        await super().call_service(domain, service, data)
        await asyncio.sleep(0.5)


def test_action_in_flight_blocks_fallback(caplog):
    tts = PassThrough()

    async def tts_error_during_action(llm):
        await llm.say("Accendo la luce")
        action = asyncio.create_task(
            llm.call("call_service", domain="light", service="turn_on", entity_id="light.x"))
        async with asyncio.timeout(5):
            while not ha.calls:  # HA has the call, but has not answered yet
                await asyncio.sleep(0.01)
        await tts.push_error("Error: TTS request failed (status 429)")
        with contextlib.suppress(BaseException):
            await action

    def factory(profile, settings, prompt):
        built.append(profile.name)
        if profile.name == "c":
            return Cascaded(FakeSTT(), FakeRealtimeLLM(tts_error_during_action), tts)
        return FakeRealtimeLLM(fallback_greets)

    built, ha = [], SlowHA()
    with caplog.at_level("INFO", logger="hacall.bot"):
        msgs, reason, _, _ = run(factory=factory, settings=fallback_cascaded_settings(), scope=LIGHT_SCOPE, ha=ha,
                                 transcriber_factory=lambda p, s: ScriptedTranscriber())
    assert built == ["c"] and ha.calls == [("light", "turn_on", {"entity_id": "light.x"})]
    assert msgs[-1] == {"type": "hangup", "reason": "ai_unavailable"} and reason == "failed"
    assert any(r.levelname == "INFO" and "fallback" in r.getMessage() for r in caplog.records)



def _request(title, context, entities=(), actions=()):
    return CallRequest(id="r2", title=title, context=context, level="urgente", dedupe_key="k",
                       created_at=0, entities=list(entities), allowed_actions=list(actions))


def run_answered(script, scope, **kw):
    """run() with a CallService holding c1 as its answered call; returns run()'s result + the service."""
    box = {}

    def on_deps(deps):
        box["svc"] = svc = CallService(deps)
        svc._active, svc._scopes["c1"] = "c1", scope
        deps.store.calls["c1"] = make_call()

    async def wrapped(llm):
        await script(llm, box["svc"])

    return (*run(wrapped, scope=scope, on_deps=on_deps, **kw), box["svc"])


def test_add_to_active_call_injects_note_and_extends_policy():
    scope = CallScope(entities=["lock.porta"], allowed_actions=[])
    req_actions = [AllowedAction("switch.turn_off", "switch.garage")]
    out = {}

    async def script(llm, svc):
        out["before"] = await llm.call("get_state", entity_id="sensor.garage")
        req = _request("Garage aperto", "Il garage è aperto", ["sensor.garage"], req_actions)
        out["added"] = await svc.add_to_call("c1", req)
        await llm._until(lambda: llm.appended)
        out["after"] = await llm.call("get_state", entity_id="sensor.garage")
        out["act"] = await llm.call("call_service", domain="switch", service="turn_off",
                                    entity_id="switch.garage")
        await llm.call("end_call")

    _, reason, llm, deps, svc = run_answered(script, scope)
    assert out["added"] is True
    assert out["before"] == {"error": "not_allowed"} and "state" in out["after"]
    assert out["act"] == {"status": "executed"}
    assert deps.ha.calls == [("switch", "turn_off", {"entity_id": "switch.garage"})]
    assert llm.appended == [{"role": "user", "content": "(Nuova segnalazione: Garage aperto. Il garage è aperto\n"
                             + actions_note(req_actions) + ")"}]
    assert "switch.turn_off su switch.garage" in llm.appended[0]["content"]
    assert deps.store.calls["c1"].context.endswith("Il garage è aperto")  # the stored context has no actions
    assert reason == "completed"
    assert not [t for t in deps.store.transcripts if t[1] == "user"]  # the note is no user turn


def test_injected_note_never_confirms_pending_action(monkeypatch):
    monkeypatch.setattr(bot, "ConfirmationGate", lambda timeout=0.5: ConfirmationGate(timeout))
    scope = CallScope(entities=["lock.porta"], allowed_actions=[AllowedAction("lock.unlock", "lock.porta")])
    out = {}

    async def script(llm, svc):
        out["ask"] = await llm.call("call_service", domain="lock", service="unlock", entity_id="lock.porta")
        await svc.add_to_call("c1", _request("sì", "sì, confermo"))
        await llm._until(lambda: llm.appended)
        out["confirm"] = await llm.call("call_service", domain="lock", service="unlock",
                                        entity_id="lock.porta", confirm=True)
        await llm.call("end_call")

    _, _, llm, deps, _ = run_answered(script, scope)
    assert out["ask"]["status"] == "needs_confirmation"
    assert out["confirm"] == {"status": "rejected", "reason": "not_confirmed"}
    assert deps.ha.calls == []


def test_add_to_call_rejects_target_keys_in_data():
    svc = CallService(SimpleNamespace())
    svc._scopes["c1"] = scope = CallScope(entities=[], allowed_actions=[])
    req = _request("x", "y", actions=[AllowedAction("light.turn_on", "light.a", data={"area_id": "k"})])
    with pytest.raises(ValueError):
        asyncio.run(svc.add_to_call("c1", req))
    assert scope.allowed_actions == []


def test_add_to_unknown_call_is_false():
    assert asyncio.run(CallService(SimpleNamespace()).add_to_call("nope", _request("x", "y"))) is False


def test_system_prompt_outgoing_call_picks_up():
    prompt = build_system_prompt(None, "Chiamata di Dario", "", [], datetime(2026, 12, 1, 9, 0), outgoing=True)
    assert "Dario sta chiamando casa" in prompt
    assert "Stai telefonando a Dario" not in prompt
    assert "Motivo della chiamata" not in prompt


def test_prompt_reminders_only_with_echos():
    now = datetime(2026, 12, 25, 9, 0)
    assert "set_reminder" not in build_system_prompt(None, "T", "", [], now)
    p = build_system_prompt(None, "T", "", [], now, reminder_devices={"echo_sala": "Echo Sala"}, people=[_st("person.dario", "home")])
    assert "set_reminder" in p and "echo_sala" in p and "person.dario (home)" in p
