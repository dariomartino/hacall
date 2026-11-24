"""Local LLM Provider connecting to Ollama or OpenAI-compatible local servers."""

import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional
import uuid
import httpx

from src.ai_providers.base import AIProvider
from src.ai_providers.openai_provider import OpenAIProvider
from src.models import (
    ActionDefinition,
    AIResponse,
    AIStreamChunk,
    ChatMessage,
    ToolCall,
)

logger = logging.getLogger(__name__)


class LocalAIProvider(AIProvider):
    """Local LLM Provider for self-hosted models (Ollama, vLLM, LM Studio)."""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "llama3.2",
        client: Optional[httpx.AsyncClient] = None,
    ):
        clean_url = base_url.rstrip("/")
        if not clean_url.endswith("/v1"):
            clean_url = f"{clean_url}/v1"
        self.base_url = clean_url
        self.model = model
        self._delegate = OpenAIProvider(
            api_key="ollama",
            model=model,
            base_url=self.base_url,
            client=client,
        )

    @property
    def name(self) -> str:
        return "local"

    def supports_audio_input(self) -> bool:
        return False

    def supports_audio_output(self) -> bool:
        return False

    def supports_tool_calling(self) -> bool:
        return True

    def format_tools(self, actions: List[ActionDefinition]) -> List[Dict[str, Any]]:
        return self._delegate.format_tools(actions)

    async def chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AIResponse:
        resp = await self._delegate.chat(
            messages=messages,
            tools=tools,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        resp.provider_name = "local"
        return resp

    async def stream_chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AsyncGenerator[AIStreamChunk, None]:
        async for chunk in self._delegate.stream_chat(
            messages=messages,
            tools=tools,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        ):
            yield chunk
