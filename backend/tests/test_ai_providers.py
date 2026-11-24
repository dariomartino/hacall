"""Unit tests for AI Providers, schemas, and provider factory."""

import pytest
from src.ai_providers.base import AIProvider
from src.ai_providers.claude import ClaudeProvider
from src.ai_providers.factory import get_ai_provider
from src.ai_providers.gemini import GeminiProvider
from src.ai_providers.local import LocalAIProvider
from src.ai_providers.mock_provider import MockAIProvider
from src.ai_providers.openai_provider import OpenAIProvider
from src.config import AddonConfig
from src.models import (
    ActionDefinition,
    AIResponse,
    ChatMessage,
    ChatRole,
    ToolCall,
)


@pytest.fixture
def sample_actions():
    return [
        ActionDefinition(
            id="act_ac",
            name="Spegni Clima",
            service="climate.turn_off",
            target_entities=["climate.gree_ac_sala_sala"],
        ),
        ActionDefinition(
            id="act_temp",
            name="Imposta Temperatura",
            service="climate.set_temperature",
            service_data={"temperature": 21.0},
            target_entities=["climate.gree_ac_sala_sala"],
        ),
    ]


# ---------------------------------------------------------------------------
# MockAIProvider Tests
# ---------------------------------------------------------------------------


def test_mock_provider_contract():
    prov = MockAIProvider(audio_input=False, audio_output=False)
    assert prov.name == "mock"
    assert prov.supports_tool_calling() is True
    assert prov.supports_audio_input() is False
    assert prov.supports_audio_output() is False


@pytest.mark.asyncio
async def test_mock_provider_rule_based_ac():
    prov = MockAIProvider()
    resp = await prov.chat([ChatMessage(role=ChatRole.USER, content="Per favore spegni il clima in sala")])
    assert resp.finish_reason == "tool_calls"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "climate__turn_off"
    assert resp.tool_calls[0].arguments["entity_id"] == "climate.gree_ac_sala_sala"


@pytest.mark.asyncio
async def test_mock_provider_rule_based_alarm():
    prov = MockAIProvider()
    resp = await prov.chat([ChatMessage(role=ChatRole.USER, content="Attiva allarme casa totale")])
    assert resp.finish_reason == "tool_calls"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "alarm_control_panel__arm_away"


@pytest.mark.asyncio
async def test_mock_provider_rule_based_covers():
    prov = MockAIProvider()
    resp = await prov.chat([ChatMessage(role=ChatRole.USER, content="Chiudi tutte le serrande")])
    assert resp.finish_reason == "tool_calls"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "cover__close_cover"


@pytest.mark.asyncio
async def test_mock_provider_rule_based_confirmation():
    prov = MockAIProvider()
    resp_yes = await prov.chat([ChatMessage(role=ChatRole.USER, content="Sì, confermo procedi")])
    assert "confermato" in resp_yes.content.lower()
    assert len(resp_yes.tool_calls) == 0

    resp_no = await prov.chat([ChatMessage(role=ChatRole.USER, content="No, lascia stare annulla")])
    assert "annullata" in resp_no.content.lower()
    assert len(resp_no.tool_calls) == 0


@pytest.mark.asyncio
async def test_mock_provider_fallback_greeting():
    prov = MockAIProvider()
    resp = await prov.chat([ChatMessage(role=ChatRole.USER, content="Ciao, che tempo fa?")])
    assert "Dario" in resp.content
    assert resp.finish_reason == "stop"


@pytest.mark.asyncio
async def test_mock_provider_programmed_queue():
    prov = MockAIProvider()
    tc = ToolCall(name="light__turn_on", arguments={"entity_id": "light.sala"})
    custom_resp = AIResponse(content="Accendo la luce.", tool_calls=[tc], finish_reason="tool_calls")
    prov.set_responses([custom_resp])

    resp = await prov.chat([ChatMessage(role=ChatRole.USER, content="accendi")])
    assert resp.content == "Accendo la luce."
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "light__turn_on"

    # Next call falls back to rule-based
    resp2 = await prov.chat([ChatMessage(role=ChatRole.USER, content="Spegni clima")])
    assert resp2.tool_calls[0].name == "climate__turn_off"


@pytest.mark.asyncio
async def test_mock_provider_stream_chat():
    prov = MockAIProvider()
    chunks = []
    async for chunk in prov.stream_chat([ChatMessage(role=ChatRole.USER, content="Ciao")]):
        chunks.append(chunk)

    assert len(chunks) > 1
    final_chunk = chunks[-1]
    assert final_chunk.is_final is True
    assert final_chunk.finish_reason == "stop"


def test_mock_provider_format_tools(sample_actions):
    prov = MockAIProvider()
    tools = prov.format_tools(sample_actions)
    assert len(tools) == 2
    assert tools[0]["function"]["name"] == "climate__turn_off"
    assert "entity_id" in tools[0]["function"]["parameters"]["properties"]
    assert tools[1]["function"]["name"] == "climate__set_temperature"
    assert "temperature" in tools[1]["function"]["parameters"]["properties"]


# ---------------------------------------------------------------------------
# GeminiProvider Tests
# ---------------------------------------------------------------------------


def test_gemini_provider_format_tools(sample_actions):
    prov = GeminiProvider(api_key="test_key")
    assert prov.supports_audio_input() is True
    assert prov.supports_audio_output() is True

    tools = prov.format_tools(sample_actions)
    assert len(tools) == 1
    decls = tools[0]["function_declarations"]
    assert len(decls) == 2
    assert decls[0]["name"] == "climate__turn_off"
    assert decls[0]["parameters"]["type"] == "OBJECT"
    assert decls[0]["parameters"]["properties"]["entity_id"]["type"] == "STRING"


def test_gemini_parse_response():
    prov = GeminiProvider(api_key="test_key")
    raw_data = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "Subito."},
                        {"functionCall": {"name": "climate__turn_off", "args": {"entity_id": "climate.ac"}}},
                    ]
                },
                "finishReason": "STOP",
            }
        ]
    }
    parsed = prov._parse_gemini_response(raw_data)
    assert parsed.content == "Subito."
    assert len(parsed.tool_calls) == 1
    assert parsed.tool_calls[0].name == "climate__turn_off"
    assert parsed.tool_calls[0].arguments["entity_id"] == "climate.ac"


# ---------------------------------------------------------------------------
# OpenAIProvider Tests
# ---------------------------------------------------------------------------


def test_openai_provider_format_tools(sample_actions):
    prov = OpenAIProvider(api_key="test_key")
    assert prov.supports_audio_input() is True
    assert prov.supports_audio_output() is True

    tools = prov.format_tools(sample_actions)
    assert len(tools) == 2
    assert tools[0]["type"] == "function"
    assert tools[0]["function"]["name"] == "climate__turn_off"
    assert tools[0]["function"]["parameters"]["type"] == "object"


def test_openai_parse_response():
    prov = OpenAIProvider(api_key="test_key")
    raw_data = {
        "choices": [
            {
                "message": {
                    "content": "Confermo spegnimento.",
                    "tool_calls": [
                        {
                            "id": "call_123",
                            "type": "function",
                            "function": {
                                "name": "climate__turn_off",
                                "arguments": '{"entity_id": "climate.sala"}',
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ]
    }
    parsed = prov._parse_openai_response(raw_data)
    assert parsed.content == "Confermo spegnimento."
    assert len(parsed.tool_calls) == 1
    assert parsed.tool_calls[0].id == "call_123"
    assert parsed.tool_calls[0].name == "climate__turn_off"
    assert parsed.tool_calls[0].arguments["entity_id"] == "climate.sala"


# ---------------------------------------------------------------------------
# ClaudeProvider Tests
# ---------------------------------------------------------------------------


def test_claude_provider_format_tools(sample_actions):
    prov = ClaudeProvider(api_key="test_key")
    assert prov.supports_audio_input() is False
    assert prov.supports_audio_output() is False

    tools = prov.format_tools(sample_actions)
    assert len(tools) == 2
    assert tools[0]["name"] == "climate__turn_off"
    assert "input_schema" in tools[0]
    assert tools[0]["input_schema"]["type"] == "object"


def test_claude_parse_response():
    prov = ClaudeProvider(api_key="test_key")
    raw_data = {
        "content": [
            {"type": "text", "text": "Chiudo le serrande."},
            {
                "type": "tool_use",
                "id": "toolu_456",
                "name": "cover__close_cover",
                "input": {"entity_id": "cover.sala"},
            },
        ],
        "stop_reason": "tool_use",
    }
    parsed = prov._parse_claude_response(raw_data)
    assert parsed.content == "Chiudo le serrande."
    assert len(parsed.tool_calls) == 1
    assert parsed.tool_calls[0].id == "toolu_456"
    assert parsed.tool_calls[0].name == "cover__close_cover"
    assert parsed.tool_calls[0].arguments["entity_id"] == "cover.sala"


# ---------------------------------------------------------------------------
# LocalAIProvider Tests
# ---------------------------------------------------------------------------


def test_local_provider_setup():
    prov = LocalAIProvider(base_url="http://localhost:11434")
    assert prov.name == "local"
    assert prov.supports_audio_input() is False
    assert prov.supports_audio_output() is False
    assert prov.base_url == "http://localhost:11434/v1"


# ---------------------------------------------------------------------------
# AI Factory Tests
# ---------------------------------------------------------------------------


def test_factory_mock_mode():
    cfg = AddonConfig(is_mock_mode=True, gemini_api_key="present")
    prov = get_ai_provider("gemini", cfg)
    assert isinstance(prov, MockAIProvider)


def test_factory_missing_keys_graceful_mock():
    # Missing Gemini key falls back to mock
    cfg = AddonConfig(gemini_api_key=None, is_mock_mode=False)
    prov = get_ai_provider("gemini", cfg)
    assert isinstance(prov, MockAIProvider)

    # Missing OpenAI key falls back to mock
    cfg_oa = AddonConfig(openai_api_key=None, is_mock_mode=False)
    assert isinstance(get_ai_provider("openai", cfg_oa), MockAIProvider)

    # Missing Claude key falls back to mock
    cfg_cl = AddonConfig(anthropic_api_key=None, is_mock_mode=False)
    assert isinstance(get_ai_provider("claude", cfg_cl), MockAIProvider)


def test_factory_with_keys():
    cfg = AddonConfig(
        gemini_api_key="gem_123",
        openai_api_key="oa_123",
        anthropic_api_key="cl_123",
        is_mock_mode=False,
    )
    assert isinstance(get_ai_provider("gemini", cfg), GeminiProvider)
    assert isinstance(get_ai_provider("openai", cfg), OpenAIProvider)
    assert isinstance(get_ai_provider("claude", cfg), ClaudeProvider)
    assert isinstance(get_ai_provider("local", cfg), LocalAIProvider)
    assert isinstance(get_ai_provider("mock", cfg), MockAIProvider)
