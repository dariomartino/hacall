"""Voice stack factory: the speech services for one call, built from a voice profile."""
from dataclasses import dataclass
from typing import ClassVar, Literal

from pipecat.services.google.gemini_live.llm import GeminiLiveLLMService, GeminiVADParams
from pipecat.services.llm_service import LLMService
from pipecat.services.openai.realtime import events
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService
from pipecat.transcriptions.language import Language

from hacall.settings import Settings, VoiceProfile


@dataclass
class Realtime:
    """One speech-to-speech service: audio in, audio out."""
    llm: LLMService
    kind: ClassVar[Literal["realtime"]] = "realtime"


@dataclass
class Cascaded:
    """Separate STT, LLM and TTS services (Task V3)."""
    stt: object
    llm: LLMService
    tts: object
    kind: ClassVar[Literal["cascaded"]] = "cascaded"


VoiceStack = Realtime | Cascaded


def build_stack(profile: VoiceProfile, settings: Settings, system_prompt: str) -> VoiceStack:
    if profile.type == "openai_realtime":
        return Realtime(build_llm(profile, settings, system_prompt))
    if profile.type == "gemini_live":
        return Realtime(_gemini_live(profile, settings, system_prompt))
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
