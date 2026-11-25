"""Voice stack factory tests: services are built, never connected."""
import asyncio
import logging

import pytest
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.services.google.gemini_live.llm import GeminiLiveLLMService
from pipecat.services.google.llm import GoogleLLMService
from pipecat.services.google.tts import GeminiTTSService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService
from pipecat.services.openai.stt import OpenAISTTService
from pipecat.services.openai.tts import OpenAITTSService
from pipecat.transcriptions.language import Language

from hacall import voice
from hacall.piper_tts import PiperHttpTTS
from hacall.settings import Settings, VoiceProfile
from hacall.voice import Cascaded, Realtime, build_stack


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


def key_of(svc):
    """The API key a built service will send (attribute names from the installed Pipecat services)."""
    if isinstance(svc, DeepgramSTTService):
        return svc._client._client_wrapper.api_key
    return getattr(svc, "_api_key", None) or svc._client.api_key


def cascaded(**kw):
    base = dict(name="c", type="cascaded", stt="openai", llm="google", tts="openai")
    return VoiceProfile(**{**base, **kw})


def build(profile, **settings_kw):
    return build_stack(profile, make_settings(anthropic_api_key="a-test", deepgram_api_key="d-test",
                                              elevenlabs_api_key="e-test", **settings_kw), "Sei Jarvis")


@pytest.mark.parametrize("component, profile_kw, cls, key, expect", [
    ("stt", dict(stt="deepgram"), DeepgramSTTService, "d-test", dict(language=Language.IT)),
    ("stt", dict(stt="deepgram", stt_model="nova-2"), DeepgramSTTService, "d-test", dict(model="nova-2")),
    ("stt", dict(stt="openai"), OpenAISTTService, "sk-test", dict(language="it")),
    ("stt", dict(stt="openai", stt_model="whisper-1"), OpenAISTTService, "sk-test", dict(model="whisper-1")),
    ("llm", dict(llm="openai_compatible"), OpenAILLMService, "sk-test",
     dict(system_instruction="Sei Jarvis")),
    ("llm", dict(llm="openai_compatible", llm_base_url="http://ollama:11434/v1", llm_model="llama3.1"),
     OpenAILLMService, "none", dict(model="llama3.1", system_instruction="Sei Jarvis")),
    ("llm", dict(llm="openai_compatible", llm_base_url="https://openrouter.ai/api/v1", llm_api_key="or-key"),
     OpenAILLMService, "or-key", {}),
    ("llm", dict(llm="anthropic", llm_model="claude-x"), AnthropicLLMService, "a-test",
     dict(model="claude-x", system_instruction="Sei Jarvis")),
    ("llm", dict(llm="google"), GoogleLLMService, "g-test", dict(system_instruction="Sei Jarvis")),
    ("tts", dict(tts="elevenlabs", tts_voice="voice-id"), ElevenLabsTTSService, "e-test",
     dict(voice="voice-id", language="it")),
    ("tts", dict(tts="openai"), OpenAITTSService, "sk-test", dict(voice="alloy")),  # service default
    ("tts", dict(tts="openai", tts_voice="nova"), OpenAITTSService, "sk-test", dict(voice="nova")),
    ("tts", dict(tts="google", tts_voice="Puck"), GeminiTTSService, "g-test",
     dict(voice="Puck", language="it-IT")),
    ("tts", dict(tts="piper", tts_base_url="http://piper:5000", tts_voice="it_IT-paola-medium"), PiperHttpTTS,
     None, dict(voice="it_IT-paola-medium")),
])
def test_build_stack_cascaded_each_component(component, profile_kw, cls, key, expect):
    stack = build(cascaded(**profile_kw))
    assert isinstance(stack, Cascaded) and stack.kind == "cascaded"
    svc = getattr(stack, component)
    assert type(svc) is cls
    if key:
        assert key_of(svc) == key
    for field, value in expect.items():
        assert getattr(svc._settings, field) == value, field


def test_build_stack_cascaded_llm_base_url_and_piper():
    stack = build(cascaded(llm="openai_compatible", llm_base_url="http://ollama:11434/v1",
                           tts="piper", tts_base_url="http://piper:5000/", tts_voice="v"))
    assert str(stack.llm._client.base_url) == "http://ollama:11434/v1/"
    assert stack.tts._url == "http://piper:5000/synthesize"


def test_cascaded_openai_key_never_sent_to_custom_base_url():
    stack = build(cascaded(llm="openai_compatible", llm_base_url="https://openrouter.ai/api/v1"))
    assert key_of(stack.llm) == "none"


class _Server:
    """A local TCP server (loopback only) that answers each request with `reply`, or never."""

    def __init__(self, reply: bytes | None):
        self.reply = reply

    async def __aenter__(self):
        async def handle(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            if self.reply is None:
                await asyncio.Event().wait()
            writer.write(self.reply)
            await writer.drain()
            writer.close()

        self.server = await asyncio.start_server(handle, "127.0.0.1", 0)
        return f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/v1"

    async def __aexit__(self, *exc):
        self.server.close()


async def test_probe_llm_any_http_response_is_reachable():
    async with _Server(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n") as url:
        await voice.probe_llm(url)


async def test_probe_llm_silent_endpoint_times_out(monkeypatch):
    monkeypatch.setattr(voice, "LLM_PROBE_TIMEOUT", 0.1)
    async with _Server(None) as url:
        with pytest.raises(ConnectionError, match="TimeoutError"):
            await voice.probe_llm(url)


class _Model:
    def __init__(self, name, actions):
        self.name, self.supported_actions = name, actions


class _FakeClient:
    def __init__(self, models=(), exc=None):
        self.aio = self
        self.models = self
        self._models, self._exc = models, exc

    async def list(self, config=None):
        if self._exc:
            raise self._exc

        async def gen():
            for m in self._models:
                yield m
        return gen()


LIVE = _Model("models/gemini-live-x", ["bidiGenerateContent"])
FLASH = _Model("models/gemini-2.5-flash", ["generateContent"])


async def test_gemini_model_check_ok(caplog):
    s = make_settings()
    s.voice_profiles[0].model = "gemini-live-x"
    with caplog.at_level(logging.INFO, logger="hacall.voice"):
        await voice.check_gemini_models(s, _FakeClient([LIVE, FLASH]))
    assert [r.levelno for r in caplog.records] == [logging.INFO]
    assert "gemini-live-x" in caplog.text and "g-test" not in caplog.text


async def test_gemini_model_check_warns_on_missing_models(caplog):
    s = make_settings()  # empty model: Pipecat's default; confirm model default
    with caplog.at_level(logging.INFO, logger="hacall.voice"):
        await voice.check_gemini_models(s, _FakeClient([LIVE]))
    warns = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 2 and "gemini-3.8-live" in warns[0] and "gemini-2.5-flash" in warns[1]


async def test_gemini_model_check_is_nonfatal_and_skips_without_key(caplog):
    with caplog.at_level(logging.INFO, logger="hacall.voice"):
        await voice.check_gemini_models(make_settings(), _FakeClient(exc=RuntimeError("boom g-test")))
        await voice.check_gemini_models(make_settings().model_copy(update={"google_api_key": ""}), _FakeClient(exc=AssertionError))
    assert "RuntimeError" in caplog.text and [r.levelno for r in caplog.records] == [logging.WARNING]


def test_redact_url():
    assert voice.redact_url("http://u:pw@host:11434/v1?key=s#f") == "http://host:11434/v1"


async def test_probe_failure_message_hides_credentials():
    with pytest.raises(ConnectionError) as e:
        await voice.probe_llm("http://u:pw@127.0.0.1:1/v1?key=secret")
    assert "pw" not in str(e.value) and "secret" not in str(e.value) and "127.0.0.1:1/v1" in str(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__
