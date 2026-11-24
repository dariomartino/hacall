"""Bot wiring tests: a scripted fake realtime LLM (test-only) drives the real Pipecat pipeline."""
import asyncio
import json
import threading
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from pipecat.frames.frames import (
    InputAudioRawFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMServiceMetadataFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    StartFrame,
    TranscriptionFrame,
    TTSTextFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.openai.realtime import events
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies
from pipecat.utils.time import time_now_iso8601

from pipecat.tests.utils import run_test

from hacall.bot import Deps, _AppInput, _TurnLedger, build_system_prompt, run_call
from hacall.settings import Settings, VoiceProfile
from hacall.store import CallRecord, Persona
from hacall.tools import AllowedAction, CallScope
from hacall.voice import build_llm

UP = FrameDirection.UPSTREAM


class FakeRealtimeLLM(FrameProcessor):
    """Stands in for OpenAIRealtimeLLMService: same frames and events, scripted content."""

    def __init__(self, script=None):
        super().__init__()
        self._register_event_handler("on_conversation_item_created")
        self.functions = {}
        self.results = []
        self._script = script
        self._started = False
        self._stops = 0
        self.audio_frames = 0
        self._tick = asyncio.Event()

    def register_function(self, name, handler):
        self.functions[name] = handler

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            # What a realtime service with its own turn detection announces at start.
            await self.broadcast_frame(LLMServiceMetadataFrame, service_name="fake",
                                       is_realtime_service=True,
                                       user_turn_strategies=ExternalUserTurnStrategies())
        elif isinstance(frame, LLMContextFrame) and not self._started:
            self._started = True
            if self._script:
                self.create_task(self._script(self))
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self._stops += 1
        elif isinstance(frame, InputAudioRawFrame):
            self.audio_frames += 1
        self._tick.set()

    async def _until(self, pred):
        async with asyncio.timeout(5):
            while not pred():
                self._tick.clear()
                await self._tick.wait()

    async def user_turn(self):
        """Speech start + stop; returns once the aggregator has opened and closed the turn."""
        n = self._stops
        await self.push_frame(ProposedUserStartedSpeakingFrame(), UP)
        await self.push_frame(ProposedUserStoppedSpeakingFrame(), UP)
        # The turn-started handler task is created before the stop is even processed,
        # and tasks run FIFO, so it has run by the time the stop frame gets here.
        await self._until(lambda: self._stops > n)

    async def audio_item(self, item_id):
        item = events.ConversationItem(id=item_id, type="message", role="user",
                                       content=[events.ItemContent(type="input_audio")])
        await self._call_event_handler("on_conversation_item_created", item_id, item)

    async def transcript(self, item_id, text):
        evt = events.ConversationItemInputAudioTranscriptionCompleted(
            type="conversation.item.input_audio_transcription.completed",
            event_id="e", item_id=item_id, content_index=0, transcript=text)
        await self.push_frame(TranscriptionFrame(text, "", time_now_iso8601(), result=evt), UP)

    async def call(self, name, **args):
        out = []

        async def cb(result, properties=None):
            out.append(result)

        await self.functions[name](SimpleNamespace(arguments=args, result_callback=cb))
        self.results.append(out[0])
        return out[0]

    async def say(self, text):
        await self.push_frame(LLMFullResponseStartFrame())
        await self.push_frame(TTSTextFrame(text, aggregated_by="sentence"))
        await self.push_frame(LLMFullResponseEndFrame())


class FakeStore:
    def __init__(self, personas=()):
        self.personas = {p.id: p for p in personas}
        self.transcripts = []
        self.actions = []

    async def get_persona(self, persona_id):
        return self.personas.get(persona_id)

    async def default_persona(self):
        return next((p for p in self.personas.values() if p.is_default), None)

    async def add_transcript(self, call_id, role, text):
        self.transcripts.append((call_id, role, text))

    async def add_action(self, call_id, service, entity_id, status, message):
        self.actions.append((call_id, service, entity_id, status))


class FakeHA:
    def __init__(self):
        self.calls = []

    def get_state(self, entity_id):
        return {"entity_id": entity_id, "state": "locked", "attributes": {}}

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


def run(script=None, factory=None, client_steps=None, scope=SCOPE, idle=300.0, ready=15.0):
    """Run one call over a TestClient WebSocket; returns (messages, end_reason, llm, deps)."""
    llm = FakeRealtimeLLM(script)
    deps = Deps(settings=make_settings(), store=FakeStore(), ha=FakeHA(), pusher=None,
                llm_factory=factory or (lambda profile, settings, prompt: llm), idle_timeout_secs=idle,
                ready_timeout_secs=ready)
    reasons = []
    done = threading.Event()
    app = FastAPI()

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        try:
            reasons.append(await run_call(websocket, make_call(), deps, scope))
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
              "lock.porta", "unlocked", "end_call", "24/11/2026 18:30"):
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
        await llm.push_frame(TTSTextFrame("Ciao Dario, a presto", aggregated_by="sentence"))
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
