"""Provider-independent confirmation: turn audio recorder, transcribers, gate feed (no network)."""
import asyncio
import io
import logging
import wave
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import InputAudioRawFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame
from pipecat.tests.utils import run_test

from hacall import confirm_audio
from hacall.confirm_audio import (
    GeminiTranscriber,
    OpenAITranscriber,
    TurnAudioRecorder,
    build_transcriber,
    feed_gate,
)
from hacall.settings import Settings, VoiceProfile
from hacall.tools import ConfirmationGate

KEY = "lock.unlock:lock.porta"


def audio(byte: int, ms: int = 10) -> InputAudioRawFrame:
    return InputAudioRawFrame(audio=bytes([byte]) * (32 * ms), sample_rate=16000, num_channels=1)


async def test_recorder_keeps_each_local_turn_with_preroll():
    starts = []
    rec = TurnAudioRecorder(on_turn_started=lambda: starts.append(1))
    frames = [audio(1), UserStartedSpeakingFrame(), audio(2), UserStoppedSpeakingFrame(),
              audio(3), UserStartedSpeakingFrame(), audio(4), UserStoppedSpeakingFrame(), audio(5)]
    await run_test(rec, frames_to_send=frames, expected_down_frames=[type(f) for f in frames])
    assert len(starts) == 2
    assert await rec.next_turn_after(0) == audio(1).audio + audio(2).audio  # pre-roll: onset before VAD
    assert await rec.next_turn_after(1) == audio(3).audio + audio(4).audio
    later = asyncio.create_task(rec.next_turn_after(2))  # turn 3 has not happened
    await asyncio.sleep(0)
    assert not later.done()
    later.cancel()


async def test_recorder_ignores_audio_not_16k_mono(caplog):
    rec = TurnAudioRecorder(preroll_secs=0)
    odd = [InputAudioRawFrame(audio=bytes(480), sample_rate=24000, num_channels=1),
           InputAudioRawFrame(audio=bytes(640), sample_rate=16000, num_channels=2)]
    frames = [UserStartedSpeakingFrame(), odd[0], audio(1), odd[1], odd[0], UserStoppedSpeakingFrame()]
    await run_test(rec, frames_to_send=frames, expected_down_frames=[type(f) for f in frames])
    assert await rec.next_turn_after(0) == audio(1).audio
    assert caplog.text.count("not 16 kHz mono") == 1


async def test_recorder_caps_turn_audio():
    rec = TurnAudioRecorder(max_secs=0.05, preroll_secs=0)
    frames = [UserStartedSpeakingFrame(), *(audio(7) for _ in range(20)), UserStoppedSpeakingFrame()]
    await run_test(rec, frames_to_send=frames)
    assert len(await rec.next_turn_after(0)) == 16000 * 2 * 0.05


class FakeRecorder:
    """Turn audio by start seq; next_turn_after mirrors TurnAudioRecorder."""

    def __init__(self, turns):
        self.turns = turns

    async def next_turn_after(self, seq):
        later = [s for s in self.turns if s > seq]
        if not later:
            await asyncio.Event().wait()
        return self.turns[min(later)]


class FakeTranscriber:
    def __init__(self, heard, fail=None, hang=False):
        self.heard, self.fail, self.hang = heard, fail, hang
        self.calls = []

    async def transcribe(self, pcm16_16k):
        self.calls.append(pcm16_16k)
        if self.hang:
            await asyncio.Event().wait()
        if self.fail:
            raise self.fail
        return self.heard.get(pcm16_16k, "")


async def confirm_with(transcriber, turns_before=1, turns_after=1):
    """Speech starts around a request, gate fed from turn audio b"t<seq>"; returns the decision."""
    gate = ConfirmationGate(timeout=6.0)
    seq = 0
    for _ in range(turns_before):
        gate.on_user_started_speaking()
        seq += 1
    gate.request(KEY)
    for _ in range(turns_after):
        gate.on_user_started_speaking()
        seq += 1
    rec = FakeRecorder({s: f"t{s}".encode() for s in range(1, seq + 1)})
    feeder = asyncio.create_task(feed_gate(gate, rec, transcriber))
    try:
        return await gate.confirmed(KEY)
    finally:
        feeder.cancel()


async def test_confirmation_audio_is_first_turn_after_request():
    # Turn 1 (the command, before the request) said "sì": only turn 2's audio may decide.
    t = FakeTranscriber({b"t1": "sì, apri la porta", b"t2": "sì"})
    assert await confirm_with(t, turns_before=1, turns_after=2)
    assert t.calls == [b"t2"]  # the command turn is never transcribed, nor any later turn

    t = FakeTranscriber({b"t1": "sì", b"t2": "aspetta", b"t3": "sì"})
    assert not await confirm_with(t, turns_before=1, turns_after=2)


async def test_transcriber_error_rejects():
    assert not await confirm_with(FakeTranscriber({}, fail=RuntimeError("quota")))


async def test_transcriber_timeout_rejects(monkeypatch):
    monkeypatch.setattr(confirm_audio, "TRANSCRIBE_TIMEOUT", 0.05)
    t = FakeTranscriber({b"t2": "sì"}, hang=True)
    assert not await confirm_with(t)
    assert t.calls == [b"t2"]


def wav_pcm(wav: bytes) -> tuple[int, int, int, bytes]:
    with wave.open(io.BytesIO(wav)) as w:
        return w.getnchannels(), w.getsampwidth(), w.getframerate(), w.readframes(w.getnframes())


async def test_gemini_transcriber_sends_wav_and_italian_prompt():
    seen = {}

    async def generate_content(*, model, contents, config):
        seen.update(model=model, contents=contents, config=config)
        return SimpleNamespace(text=" sì \n")

    t = GeminiTranscriber("g-key")
    t._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    assert await t.transcribe(b"\x01\x02" * 100) == "sì"
    assert seen["model"] == "gemini-2.5-flash"
    assert seen["config"].thinking_config.thinking_budget == 0  # transcription needs no thinking
    prompt, part = seen["contents"]
    assert "Trascrivi esattamente in italiano" in prompt
    assert part.inline_data.mime_type == "audio/wav"
    assert wav_pcm(part.inline_data.data) == (1, 2, 16000, b"\x01\x02" * 100)


async def test_openai_transcriber_sends_wav():
    seen = {}

    async def create(*, model, file, language):
        seen.update(model=model, file=file, language=language)
        return SimpleNamespace(text="sì")

    t = OpenAITranscriber("sk-key")
    t._client = SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)))
    assert await t.transcribe(b"\x03\x04" * 100) == "sì"
    assert (seen["model"], seen["language"]) == ("gpt-4o-mini-transcribe", "it")
    assert wav_pcm(seen["file"][1])[3] == b"\x03\x04" * 100


async def test_transcribers_skip_empty_audio():
    for t in (GeminiTranscriber("g"), OpenAITranscriber("o")):
        t._client = None  # any call would fail
        assert await t.transcribe(b"") == ""


def settings(**keys):
    return Settings(pairing_code="1", voice_profiles=[VoiceProfile(name="g", type="gemini_live")],
                    default_voice_profile="g", ha_url="h", ha_token="t", **keys)


def test_transcriber_selection():
    gemini = VoiceProfile(name="g", type="gemini_live")
    cascaded = VoiceProfile(name="c", type="cascaded")
    assert isinstance(build_transcriber(gemini, settings(google_api_key="g", openai_api_key="o")),
                      GeminiTranscriber)
    assert isinstance(build_transcriber(cascaded, settings(google_api_key="g", openai_api_key="o")),
                      GeminiTranscriber)
    assert isinstance(build_transcriber(cascaded, settings(openai_api_key="o")), OpenAITranscriber)
    with pytest.raises(ValueError):
        build_transcriber(gemini, settings(openai_api_key="o"))
    with pytest.raises(ValueError):
        build_transcriber(cascaded, settings())


def test_confirm_model_setting_overrides_defaults():
    g = build_transcriber(VoiceProfile(name="g", type="gemini_live"), settings(google_api_key="g"))
    assert g._model == "gemini-2.5-flash"
    g = build_transcriber(VoiceProfile(name="g", type="gemini_live"),
                          settings(google_api_key="g", confirm_model="gemini-x"))
    assert g._model == "gemini-x"
    c = VoiceProfile(name="c", type="cascaded")
    assert build_transcriber(c, settings(openai_api_key="o"))._model == "gpt-4o-mini-transcribe"
    assert build_transcriber(c, settings(openai_api_key="o", confirm_model="m"))._model == "m"


async def test_transcriber_failure_log_has_message_truncated(caplog):
    err = RuntimeError("429 RESOURCE_EXHAUSTED " + "x" * 400)
    with caplog.at_level(logging.WARNING, logger="hacall.confirm_audio"):
        assert await confirm_audio._transcribe(FakeTranscriber({}, fail=err), b"a") == ""
    msg = caplog.records[-1].getMessage()
    assert "RuntimeError" in msg and "429 RESOURCE_EXHAUSTED" in msg and len(msg) < 400
