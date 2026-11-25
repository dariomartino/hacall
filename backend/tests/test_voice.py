"""Voice stack factory tests: services are built, never connected."""
import pytest
from pipecat.services.google.gemini_live.llm import GeminiLiveLLMService
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService

from hacall.settings import Settings, VoiceProfile
from hacall.voice import Realtime, build_stack


def make_settings(**kw):
    return Settings(pairing_code="12345678", google_api_key="g-test", openai_api_key="sk-test",
                    voice_profiles=[VoiceProfile(name="gemini", type="gemini_live")],
                    default_voice_profile="gemini", ha_url="ws://ha", ha_token="t", **kw)


def test_build_stack_gemini():
    stack = build_stack(VoiceProfile(name="g", type="gemini_live", voice="Puck", model="models/x"),
                        make_settings(), "Sei Jarvis")
    assert isinstance(stack, Realtime) and stack.kind == "realtime"
    llm = stack.llm
    assert isinstance(llm, GeminiLiveLLMService)
    assert llm._api_key == "g-test"
    assert (llm._settings.model, llm._settings.voice) == ("models/x", "Puck")
    assert llm._settings.system_instruction == "Sei Jarvis"
    assert llm._settings.language == "it-IT"
    assert llm._vad_disabled  # turns come from local Silero VAD


def test_build_stack_gemini_blank_model_and_voice_use_pipecat_defaults():
    default = GeminiLiveLLMService(api_key="x")._settings
    llm = build_stack(VoiceProfile(name="g", type="gemini_live", model="", voice=""), make_settings(), "p").llm
    assert (llm._settings.model, llm._settings.voice) == (default.model, default.voice)


def test_build_stack_openai_is_realtime():
    stack = build_stack(VoiceProfile(name="o", type="openai_realtime"), make_settings(), "p")
    assert stack.kind == "realtime" and isinstance(stack.llm, OpenAIRealtimeLLMService)


def test_build_stack_unknown_type():
    profile = VoiceProfile.model_construct(name="x", type="nope", model=None, voice=None)
    with pytest.raises(ValueError):
        build_stack(profile, make_settings(), "p")
