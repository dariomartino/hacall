"""Anthropic Claude AI Provider implementation with tool use format."""

import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional
import uuid
import httpx

from src.ai_providers.base import AIProvider
from src.models import (
    ActionDefinition,
    AIResponse,
    AIStreamChunk,
    ChatMessage,
    ChatRole,
    ToolCall,
)

logger = logging.getLogger(__name__)


class ClaudeProvider(AIProvider):
    """Anthropic Claude Provider supporting tools schema and text reasoning."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "claude-3-5-sonnet-20241022",
        base_url: str = "https://api.anthropic.com/v1",
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.api_key = api_key or ""
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._client = client

    @property
    def name(self) -> str:
        return "claude"

    def supports_audio_input(self) -> bool:
        return False

    def supports_audio_output(self) -> bool:
        return False

    def supports_tool_calling(self) -> bool:
        return True

    def format_tools(self, actions: List[ActionDefinition]) -> List[Dict[str, Any]]:
        tools = []
        for action in actions:
            clean_name = action.service.replace(".", "__")
            properties: Dict[str, Any] = {}
            if action.target_entities:
                properties["entity_id"] = {
                    "type": "string",
                    "enum": action.target_entities,
                    "description": "Target Home Assistant entity ID",
                }
            if "temperature" in action.service_data or action.service == "climate.set_temperature":
                properties["temperature"] = {
                    "type": "number",
                    "description": "Target temperature in Celsius",
                }
            tools.append({
                "name": clean_name,
                "description": action.description or action.name,
                "input_schema": {
                    "type": "object",
                    "properties": properties,
                    "required": ["entity_id"] if action.target_entities else [],
                },
            })
        return tools

    def _format_messages(
        self,
        messages: List[ChatMessage],
    ) -> List[Dict[str, Any]]:
        formatted = []
        for m in messages:
            if m.role == ChatRole.SYSTEM:
                continue
            role = "user" if m.role == ChatRole.USER else "assistant"
            content_blocks = []
            if m.content:
                content_blocks.append({"type": "text", "text": m.content})
            if m.tool_calls:
                for tc in m.tool_calls:
                    content_blocks.append({
                        "type": "tool_use",
                        "id": tc.id,
                        "name": tc.name,
                        "input": tc.arguments,
                    })
            if content_blocks:
                formatted.append({"role": role, "content": content_blocks})
        return formatted

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers = {
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            }
            self._client = httpx.AsyncClient(headers=headers, timeout=30.0)
        return self._client

    async def chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AIResponse:
        client = await self._get_client()
        url = f"{self.base_url}/messages"

        # Extract system prompt if present in messages
        sys_prompt = system_prompt
        if not sys_prompt:
            for m in messages:
                if m.role == ChatRole.SYSTEM and m.content:
                    sys_prompt = m.content
                    break

        body: Dict[str, Any] = {
            "model": self.model,
            "messages": self._format_messages(messages),
            "max_tokens": max_tokens or 1024,
            "temperature": temperature,
        }
        if sys_prompt:
            body["system"] = sys_prompt
        if tools:
            body["tools"] = tools

        try:
            resp = await client.post(url, json=body)
            resp.raise_for_status()
            data = resp.json()
            return self._parse_claude_response(data)
        except Exception as e:
            logger.error(f"Claude API request failed: {e}")
            return AIResponse(
                content=f"Errore nella chiamata ad Anthropic Claude: {str(e)}",
                finish_reason="error",
                provider_name="claude",
            )

    def _parse_claude_response(self, data: Dict[str, Any]) -> AIResponse:
        content_parts = []
        tool_calls: List[ToolCall] = []

        for block in data.get("content", []):
            if block.get("type") == "text":
                content_parts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.get("id", str(uuid.uuid4())),
                        name=block.get("name", ""),
                        arguments=block.get("input", {}),
                    )
                )

        stop_reason = data.get("stop_reason", "end_turn")
        finish_reason = "tool_calls" if tool_calls else stop_reason

        return AIResponse(
            content=" ".join(content_parts) if content_parts else None,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            provider_name="claude",
            raw_response=data,
        )

    async def stream_chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AsyncGenerator[AIStreamChunk, None]:
        full = await self.chat(
            messages=messages,
            tools=tools,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        if full.content:
            tokens = full.content.split(" ")
            for i, token in enumerate(tokens):
                chunk = token + (" " if i < len(tokens) - 1 else "")
                yield AIStreamChunk(delta_content=chunk, is_final=False)

        yield AIStreamChunk(
            delta_content=None,
            delta_tool_calls=full.tool_calls or None,
            is_final=True,
            finish_reason=full.finish_reason,
        )
