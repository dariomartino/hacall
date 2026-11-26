"""Provider-independent spoken confirmation: local turn audio, one-shot transcription, gate feed.

For voice stacks whose transcripts cannot be tied to a turn (Gemini Live: no item ids,
sentence-split with a timeout flush; cascaded STT), the confirmation gate never sees the
provider's transcripts. TurnAudioRecorder keeps each local VAD turn's audio, and feed_gate
transcribes only the turn the gate is waiting for: the first one whose speech started
after the request.
"""
import asyncio
import io
import logging
import wave
from collections.abc import Callable
from typing import Protocol

from google import genai
from google.genai import types
from openai import AsyncOpenAI
from pipecat.frames.frames import InputAudioRawFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame
from pipecat.processors.frame_processor import FrameProcessor

from hacall.settings import Settings, VoiceProfile
from hacall.tools import ConfirmationGate

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000  # the app's input rate (the "ready" message's in_sample_rate)
TRANSCRIBE_TIMEOUT = 5.0  # inside the gate's 6.0 s: a slow transcription rejects, never hangs
GEMINI_TRANSCRIBE_MODEL = "gemini-2.5-flash"
OPENAI_TRANSCRIBE_MODEL = "gpt-4o-mini-transcribe"
TRANSCRIBE_PROMPT = ("Trascrivi esattamente in italiano, solo il testo pronunciato, senza aggiungere "
                     "nulla. Se non si sente parlato rispondi con una stringa vuota.")


class ConfirmationTranscriber(Protocol):
    async def transcribe(self, pcm16_16k: bytes) -> str: ...


def _wav(pcm16_16k: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm16_16k)
    return buf.getvalue()


class GeminiTranscriber:
    def __init__(self, api_key: str, model: str = GEMINI_TRANSCRIBE_MODEL):
        self._client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        self._model = model

    async def transcribe(self, pcm16_16k: bytes) -> str:
        if not pcm16_16k:
            return ""  # no speech captured: nothing a model could hear, or hallucinate
        part = types.Part.from_bytes(data=_wav(pcm16_16k), mime_type="audio/wav")
        r = await self._client.aio.models.generate_content(
            model=self._model, contents=[TRANSCRIBE_PROMPT, part],
            # Thinking adds latency inside the gate's wait and nothing to a verbatim transcript.
            config=types.GenerateContentConfig(thinking_config=types.ThinkingConfig(thinking_budget=0)))
        return (r.text or "").strip()


class OpenAITranscriber:
    def __init__(self, api_key: str, model: str = OPENAI_TRANSCRIBE_MODEL):
        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model

    async def transcribe(self, pcm16_16k: bytes) -> str:
        if not pcm16_16k:
            return ""
        r = await self._client.audio.transcriptions.create(
            model=self._model, file=("turn.wav", _wav(pcm16_16k), "audio/wav"), language="it")
        return (r.text or "").strip()


def build_transcriber(profile: VoiceProfile, settings: Settings) -> ConfirmationTranscriber:
    """gemini_live: Gemini. cascaded: Gemini if google_api_key, else OpenAI."""
    if settings.google_api_key:
        return GeminiTranscriber(settings.google_api_key, settings.confirm_model or GEMINI_TRANSCRIBE_MODEL)
    if profile.type == "cascaded" and settings.openai_api_key:
        return OpenAITranscriber(settings.openai_api_key, settings.confirm_model or OPENAI_TRANSCRIBE_MODEL)
    raise ValueError(f"no confirmation transcriber for voice profile {profile.name!r}")


class TurnAudioRecorder(FrameProcessor):
    """Keeps the input audio of each local user turn, numbered by speech start.

    Place it right after the mute/ready filter (so muted audio is never recorded) and
    before the user aggregator, whose local VAD turn frames it receives as upstream
    broadcasts. Turn n is the audio between the n-th UserStartedSpeakingFrame and the
    next UserStoppedSpeakingFrame, plus `preroll_secs` of audio from before the start
    (VAD confirms speech only after its onset), capped at `max_secs`.
    `on_turn_started` runs synchronously on each start, before any of that turn's audio.
    """

    def __init__(self, on_turn_started: Callable[[], None] | None = None,
                 max_secs: float = 15.0, preroll_secs: float = 0.5):
        super().__init__()
        self._on_turn_started = on_turn_started
        self._max = int(SAMPLE_RATE * 2 * max_secs)
        self._preroll_max = int(SAMPLE_RATE * 2 * preroll_secs)
        self._seq = 0
        self._preroll = bytearray()
        self._current: bytearray | None = None
        self._turns: dict[int, bytes] = {}
        self._changed = asyncio.Event()
        self._warned_format = False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            if (frame.sample_rate, frame.num_channels) != (SAMPLE_RATE, 1):
                if not self._warned_format:  # the byte maths below assumes 16 kHz mono
                    self._warned_format = True
                    log.warning("ignoring input audio not 16 kHz mono (%s Hz, %s ch)",
                                frame.sample_rate, frame.num_channels)
            elif self._current is not None:
                self._current += frame.audio[:self._max - len(self._current)]
            elif self._preroll_max:
                self._preroll = (self._preroll + frame.audio)[-self._preroll_max:]
        elif isinstance(frame, UserStartedSpeakingFrame):
            self._end_turn()  # a start without a stop still closes the previous turn
            self._seq += 1
            self._current, self._preroll = self._preroll[-self._max:], bytearray()
            if self._on_turn_started:
                self._on_turn_started()
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self._end_turn()
        await self.push_frame(frame, direction)

    def _end_turn(self):
        if self._current is None:
            return
        self._turns[self._seq] = bytes(self._current)
        self._current = None
        self._changed.set()

    async def next_turn_after(self, seq: int) -> bytes:
        """Audio of the first turn whose speech start is numbered above `seq`, once it ends.

        Turns up to the one returned are dropped: callers read forward only.
        """
        while not (later := [s for s in self._turns if s > seq]):
            self._changed.clear()
            await self._changed.wait()
        turn = min(later)
        audio = self._turns[turn]
        for s in [s for s in self._turns if s <= turn]:
            del self._turns[s]
        return audio


async def _transcribe(transcriber: ConfirmationTranscriber, audio: bytes) -> str:
    """The turn's text, or "" on any error or timeout: a failed transcription never confirms."""
    try:
        async with asyncio.timeout(TRANSCRIBE_TIMEOUT):
            text = await transcriber.transcribe(audio)
    except Exception as e:  # noqa: BLE001 - any failure must reject, not crash the feed
        log.warning("confirmation transcription failed: %s: %.300s", type(e).__name__, e)
        return ""
    log.debug("confirmation transcript: %r", text)
    return text


async def feed_gate(gate: ConfirmationGate, recorder, transcriber: ConfirmationTranscriber) -> None:
    """Gives the gate one transcript per local turn, in turn order; runs until cancelled.

    The recorder's on_turn_started must be the gate's on_user_started_speaking and
    nothing else may call it, so turn numbers here are the gate's speech-start numbers.
    Only a turn the gate awaits (the first started after its request) is transcribed;
    every other turn reaches the gate empty, which keeps its FIFO aligned.
    """
    seq = 0
    while True:
        audio = await recorder.next_turn_after(seq)
        seq += 1
        gate.on_user_turn(await _transcribe(transcriber, audio) if gate.awaits_turn(seq) else "")
