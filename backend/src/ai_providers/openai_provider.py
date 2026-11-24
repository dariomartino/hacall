"""OpenAI GPT-4o Provider implementation with standard tool calling."""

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


class OpenAIProvider(AIProvider):
    """OpenAI GPT-4o Provider supporting standard tool calling and realtime audio metadata."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "gpt-4o",
        base_url: str = "https://api.openai.com/v1",
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.api_key = api_key or ""
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._client = client

    @property
    def name(self) -> str:
        return "openai"

    def supports_audio_input(self) -> bool:
        return True

    def supports_audio_output(self) -> bool:
        return True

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
                "type": "function",
                "function": {
                    "name": clean_name,
                    "description": action.description or action.name,
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": ["entity_id"] if action.target_entities else [],
                    },
                },
            })
        return tools

    def _format_messages(
        self,
        messages: List[ChatMessage],
        system_prompt: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})

        for m in messages:
            entry: Dict[str, Any] = {"role": m.role.value}
            if m.content is not None:
                entry["content"] = m.content
            if m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in m.tool_calls
                ]
            if m.tool_call_id:
                entry["tool_call_id"] = m.tool_call_id
            if m.name:
                entry["name"] = m.name
            formatted.append(entry)
        return formatted

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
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
        url = f"{self.base_url}/chat/completions"

        body: Dict[str, Any] = {
            "model": self.model,
            "messages": self._format_messages(messages, system_prompt),
            "temperature": temperature,
        }
        if max_tokens:
            body["max_tokens"] = max_tokens
        if tools:
            body["tools"] = tools

        try:
            resp = await client.post(url, json=body)
            resp.raise_for_status()
            data = resp.json()
            return self._parse_openai_response(data)
        except Exception as e:
            logger.error(f"OpenAI API request failed: {e}")
            return AIResponse(
                content=f"Errore nella chiamata a OpenAI: {str(e)}",
                finish_reason="error",
                provider_name="openai",
            )

    def _parse_openai_response(self, data: Dict[str, Any]) -> AIResponse:
        choices = data.get("choices", [])
        if not choices:
            return AIResponse(content=None, finish_reason="stop", provider_name="openai")

        choice = choices[0]
        msg = choice.get("message", {})
        content = msg.get("content")
        raw_tcs = msg.get("tool_calls", [])

        tool_calls: List[ToolCall] = []
        for raw in raw_tcs:
            func = raw.get("function", {})
            args_str = func.get("arguments", "{}")
            try:
                args = json.loads(args_str)
            except Exception:
                args = {"raw": args_str}
            tool_calls.append(
                ToolCall(
                    id=raw.get("id", str(uuid.uuid4())),
                    name=func.get("name", ""),
                    arguments=args,
                )
            )

        finish_reason = choice.get("finish_reason", "stop")
        return AIResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            provider_name="openai",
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
