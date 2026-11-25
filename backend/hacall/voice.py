"""Voice stack factory: the speech services for one call, built from a voice profile."""
from dataclasses import dataclass
from typing import ClassVar, Literal

import aiohttp
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.services.google.gemini_live.llm import GeminiLiveLLMService, GeminiVADParams
from pipecat.services.google.llm import GoogleLLMService
from pipecat.services.google.tts import GeminiTTSService
from pipecat.services.llm_service import LLMService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.openai.realtime import events
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService
from pipecat.services.openai.stt import OpenAISTTService
from pipecat.services.openai.tts import OpenAITTSService
from pipecat.services.piper.tts import PiperHttpTTSService
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.transcriptions.language import Language

from hacall.settings import Settings, VoiceProfile


@dataclass
class Realtime:
    """One speech-to-speech service: audio in, audio out."""
    llm: LLMService
    kind: ClassVar[Literal["realtime"]] = "realtime"


@dataclass
class Cascaded:
    """Separate STT, LLM and TTS services, chained in the call pipeline."""
    stt: STTService
    llm: LLMService
    tts: TTSService
    http: aiohttp.ClientSession | None = None  # owned by the stack (Piper): close when the call ends
    kind: ClassVar[Literal["cascaded"]] = "cascaded"


VoiceStack = Realtime | Cascaded


def build_stack(profile: VoiceProfile, settings: Settings, system_prompt: str) -> VoiceStack:
    if profile.type == "openai_realtime":
        return Realtime(build_llm(profile, settings, system_prompt))
    if profile.type == "gemini_live":
        return Realtime(_gemini_live(profile, settings, system_prompt))
    if profile.type == "cascaded":
        stt, llm = _stt(profile, settings), _llm(profile, settings, system_prompt)
        return Cascaded(stt, llm, *_tts(profile, settings))  # last: nothing can raise after its session
    raise ValueError(f"unsupported voice profile type {profile.type!r}")


def build_llm(profile: VoiceProfile, settings: Settings, system_prompt: str) -> LLMService:
    """The OpenAI Realtime service for an openai_realtime profile."""
    if profile.type != "openai_realtime":
        raise ValueError(f"unsupported voice profile type {profile.type!r}")
    session = events.SessionProperties(audio=events.AudioConfiguration(
        # Turns come from local Silero VAD; server VAD would duplicate them (see the service
        # docstring) and break the one-commit-per-turn ordering the confirmation gate relies on.
        input=events.AudioInput(transcription=events.InputAudioTranscription(language="it"),
                                turn_detection=False),
        output=events.AudioOutput(voice=profile.voice)))
    return OpenAIRealtimeLLMService(
        api_key=settings.openai_api_key,
        settings=OpenAIRealtimeLLMService.Settings(
            model=profile.model, system_instruction=system_prompt, session_properties=session))


def _gemini_live(profile: VoiceProfile, settings: Settings, system_prompt: str) -> GeminiLiveLLMService:
    # Server VAD off: the local Silero turns (UserStarted/StoppedSpeakingFrame from the user
    # aggregator) become activity_start/activity_end, so Gemini's turns are the gate's turns.
    # Input transcription is always on in Pipecat's Gemini Live session config.
    overrides = {k: v for k, v in (("model", profile.model), ("voice", profile.voice)) if v}
    return GeminiLiveLLMService(
        api_key=settings.google_api_key,
        settings=GeminiLiveLLMService.Settings(
            system_instruction=system_prompt, language=Language(profile.language),
            vad=GeminiVADParams(disabled=True), **overrides))


def _given(**kw) -> dict:
    """Only the options the profile sets: a blank one keeps the Pipecat service default."""
    return {k: v for k, v in kw.items() if v}


def _stt(p: VoiceProfile, settings: Settings) -> STTService:
    opts = _given(model=p.stt_model, language=Language(p.language))
    if p.stt == "deepgram":
        return DeepgramSTTService(api_key=settings.deepgram_api_key, settings=DeepgramSTTService.Settings(**opts))
    if p.stt == "openai":
        return OpenAISTTService(api_key=settings.openai_api_key, settings=OpenAISTTService.Settings(**opts))
    raise ValueError(f"unsupported stt {p.stt!r}")


def _llm(p: VoiceProfile, settings: Settings, system_prompt: str) -> LLMService:
    opts = _given(model=p.llm_model, system_instruction=system_prompt)
    if p.llm == "openai_compatible":
        # A custom endpoint never gets the OpenAI key; local servers (Ollama) need no key at all.
        key = p.llm_api_key or ("none" if p.llm_base_url else settings.openai_api_key)
        return OpenAILLMService(api_key=key, base_url=p.llm_base_url, settings=OpenAILLMService.Settings(**opts))
    if p.llm == "anthropic":
        return AnthropicLLMService(api_key=settings.anthropic_api_key, settings=AnthropicLLMService.Settings(**opts))
    if p.llm == "google":
        return GoogleLLMService(api_key=settings.google_api_key, settings=GoogleLLMService.Settings(**opts))
    raise ValueError(f"unsupported llm {p.llm!r}")


def _tts(p: VoiceProfile, settings: Settings) -> tuple[TTSService, aiohttp.ClientSession | None]:
    language = Language(p.language)
    if p.tts == "elevenlabs":
        return ElevenLabsTTSService(api_key=settings.elevenlabs_api_key, settings=ElevenLabsTTSService.Settings(
            **_given(voice=p.tts_voice, language=language))), None
    if p.tts == "openai":  # the voice sets the language: it follows the text
        return OpenAITTSService(api_key=settings.openai_api_key,
                                settings=OpenAITTSService.Settings(**_given(voice=p.tts_voice))), None
    if p.tts == "google":  # Gemini API backend: works with an AI Studio key, no service account
        return GeminiTTSService(api_key=settings.google_api_key, settings=GeminiTTSService.Settings(
            **_given(voice=p.tts_voice, language=language))), None
    if p.tts == "piper":
        http = aiohttp.ClientSession()
        return PiperHttpTTSService(base_url=p.tts_base_url, aiohttp_session=http,
                                   settings=PiperHttpTTSService.Settings(**_given(voice=p.tts_voice))), http
    raise ValueError(f"unsupported tts {p.tts!r}")


LLM_PROBE_TIMEOUT = 5.0


async def probe_llm(base_url: str) -> None:
    """Raises unless something answers HTTP at {base_url}/models; any status counts as reachable.

    No credentials are sent: a 401 still proves the endpoint is up.
    """
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=LLM_PROBE_TIMEOUT)) as http:
        async with http.get(f"{base_url.rstrip('/')}/models"):
            pass
