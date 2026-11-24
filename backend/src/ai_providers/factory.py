"""AI Provider Factory selecting and initializing active provider."""

import logging
from typing import Optional

from src.ai_providers.base import AIProvider
from src.ai_providers.claude import ClaudeProvider
from src.ai_providers.gemini import GeminiProvider
from src.ai_providers.local import LocalAIProvider
from src.ai_providers.mock_provider import MockAIProvider
from src.ai_providers.openai_provider import OpenAIProvider
from src.config import AddonConfig

logger = logging.getLogger(__name__)

_custom_provider: Optional[AIProvider] = None


def register_custom_provider(provider: Optional[AIProvider]) -> None:
    """Register a custom or shared AIProvider singleton."""
    global _custom_provider
    _custom_provider = provider


def get_ai_provider(
    provider_name: Optional[str] = None,
    config: Optional[AddonConfig] = None,
) -> AIProvider:
    """Factory creating an AIProvider based on name and configuration.

    Respects config.is_mock_mode and gracefully falls back to MockAIProvider
    when API keys are missing in test or unconfigured environments.
    """
    if config is None:
        from src.config import load_config
        config = load_config()

    chosen = (provider_name or config.default_ai_provider or "mock").lower()

    if _custom_provider is not None and (chosen == "mock" or getattr(_custom_provider, "name", "") == chosen):
        return _custom_provider

    if chosen == "local":
        return LocalAIProvider(base_url=config.local_model_url)

    if config.is_mock_mode or chosen == "mock":
        return MockAIProvider()

    if chosen == "gemini":
        if not config.gemini_api_key:
            logger.warning("Gemini API key missing; falling back to MockAIProvider")
            return MockAIProvider()
        return GeminiProvider(api_key=config.gemini_api_key)

    if chosen in ("openai", "gpt-4o"):
        if not config.openai_api_key:
            logger.warning("OpenAI API key missing; falling back to MockAIProvider")
            return MockAIProvider()
        return OpenAIProvider(api_key=config.openai_api_key)

    if chosen in ("claude", "anthropic"):
        if not config.anthropic_api_key:
            logger.warning("Anthropic API key missing; falling back to MockAIProvider")
            return MockAIProvider()
        return ClaudeProvider(api_key=config.anthropic_api_key)

    if chosen in ("local", "ollama"):
        return LocalAIProvider(base_url=config.local_model_url or "http://localhost:11434")

    logger.warning(f"Unknown AI provider '{chosen}'; falling back to MockAIProvider")
    return MockAIProvider()
