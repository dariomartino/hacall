"""Voice LLM factory: one realtime speech-to-speech service per call."""
from pipecat.services.llm_service import LLMService
from pipecat.services.openai.realtime import events
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService

from hacall.settings import Settings, VoiceProfile


def build_llm(profile: VoiceProfile, settings: Settings, system_prompt: str) -> LLMService:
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
