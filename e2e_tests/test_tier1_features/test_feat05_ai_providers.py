"""Feature 5: AI Provider Abstraction (T1-AIP) Test Cases."""
import pytest
import httpx
from src.ai_providers.factory import get_ai_provider
from src.ai_providers.gemini import GeminiProvider
from src.ai_providers.openai_provider import OpenAIProvider
from src.ai_providers.claude import ClaudeProvider
from src.ai_providers.mock_provider import MockAIProvider
from src.models import ActionDefinition, ChatMessage, ChatRole


@pytest.fixture
def sample_actions():
    return [
        ActionDefinition(
            id="act_clima",
            name="Spegni Clima",
            service="climate.turn_off",
            target_entities=["climate.gree_ac_sala_sala"],
            requires_confirmation=True,
            description="Spegne il climatizzatore della sala",
        ),
        ActionDefinition(
            id="act_temp",
            name="Imposta Temperatura",
            service="climate.set_temperature",
            service_data={"temperature": 22.0},
            target_entities=["climate.gree_ac_sala_sala"],
            requires_confirmation=False,
            description="Imposta temperatura a 22 gradi",
        ),
    ]


@pytest.mark.tier1
async def test_mock_ai_provider_dialogue_turn():
    """E2E-T1-AIP-01: MockAIProvider Deterministic Dialogue Turn."""
    provider = MockAIProvider()
    resp = await provider.chat(messages=[
        ChatMessage(role=ChatRole.USER, content="Ciao, spegni il clima per favore")
    ])
    assert resp.provider_name == "mock"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "climate__turn_off"
    assert resp.tool_calls[0].arguments["entity_id"] == "climate.gree_ac_sala_sala"


@pytest.mark.tier1
def test_gemini_provider_function_declaration_formatting(sample_actions):
    """E2E-T1-AIP-02: GeminiProvider Function Declaration Formatting."""
    provider = GeminiProvider(api_key="test_gemini_key")
    tools = provider.format_tools(sample_actions)

    assert len(tools) == 1
    assert "function_declarations" in tools[0]
    decls = tools[0]["function_declarations"]
    assert len(decls) == 2
    assert decls[0]["name"] == "climate__turn_off"
    assert decls[0]["parameters"]["type"] == "OBJECT"
    assert "entity_id" in decls[0]["parameters"]["properties"]
    assert decls[0]["parameters"]["properties"]["entity_id"]["type"] == "STRING"


@pytest.mark.tier1
def test_openai_provider_tool_mapping(sample_actions):
    """E2E-T1-AIP-03: OpenAIProvider Chat Completions Schema Mapping."""
    provider = OpenAIProvider(api_key="test_openai_key")
    tools = provider.format_tools(sample_actions)

    assert len(tools) == 2
    assert tools[0]["type"] == "function"
    fn = tools[0]["function"]
    assert fn["name"] == "climate__turn_off"
    assert fn["parameters"]["type"] == "object"
    assert "entity_id" in fn["parameters"]["properties"]


@pytest.mark.tier1
def test_claude_provider_tool_use_block_formatting(sample_actions):
    """E2E-T1-AIP-04: ClaudeProvider Tool Use Block Schema Formatting."""
    provider = ClaudeProvider(api_key="test_claude_key")
    tools = provider.format_tools(sample_actions)

    assert len(tools) == 2
    assert tools[0]["name"] == "climate__turn_off"
    assert "input_schema" in tools[0]
    assert tools[0]["input_schema"]["type"] == "object"
    assert "entity_id" in tools[0]["input_schema"]["properties"]


@pytest.mark.tier1
async def test_ai_router_runtime_provider_switching(rest_client: httpx.AsyncClient):
    """E2E-T1-AIP-05: AI Router Runtime Provider Switching via Config API."""
    put_resp = await rest_client.put("/api/config", json={"default_ai_provider": "gemini"})
    assert put_resp.status_code == 200
    assert put_resp.json()["default_ai_provider"] == "gemini"

    health = await rest_client.get("/health")
    assert health.status_code == 200
    assert health.json()["active_provider"] == "gemini"
