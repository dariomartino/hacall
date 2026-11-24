"""Google Gemini AI Provider implementation with audio metadata and tool calling."""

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


class GeminiProvider(AIProvider):
    """Google Gemini AI Provider supporting tool calling and multimodal streaming."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "gemini-2.0-flash",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        client: Optional[httpx.AsyncClient] = None,
    ):
        self.api_key = api_key or ""
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._client = client

    @property
    def name(self) -> str:
        return "gemini"

    def supports_audio_input(self) -> bool:
        return True

    def supports_audio_output(self) -> bool:
        return True

    def supports_tool_calling(self) -> bool:
        return True

    def format_tools(self, actions: List[ActionDefinition]) -> List[Dict[str, Any]]:
        """Format actions according to Gemini function declaration schema."""
        declarations = []
        for action in actions:
            properties = {}
            if action.target_entities:
                properties["entity_id"] = {
                    "type": "STRING",
                    "enum": action.target_entities,
                    "description": "Home Assistant target entity ID",
                }
            if "temperature" in action.service_data or action.service == "climate.set_temperature":
                properties["temperature"] = {
                    "type": "NUMBER",
                    "description": "Target temperature in Celsius",
                }
            declarations.append({
                "name": action.service.replace(".", "__"),
                "description": action.description or action.name,
                "parameters": {
                    "type": "OBJECT",
                    "properties": properties,
                    "required": ["entity_id"] if action.target_entities else [],
                },
            })
        return [{"function_declarations": declarations}] if declarations else []

    def _format_contents(
        self,
        messages: List[ChatMessage],
        system_prompt: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        contents = []
        for msg in messages:
            role = "user" if msg.role in (ChatRole.USER, ChatRole.SYSTEM) else "model"
            parts = []
            if msg.content:
                parts.append({"text": msg.content})
            if msg.tool_calls:
                for tc in msg.tool_calls:
                    parts.append({
                        "functionCall": {
                            "name": tc.name,
                            "args": tc.arguments,
                        }
                    })
            if parts:
                contents.append({"role": role, "parts": parts})
        return contents

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=30.0)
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
        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"

        body: Dict[str, Any] = {
            "contents": self._format_contents(messages, system_prompt),
            "generationConfig": {
                "temperature": temperature,
            },
        }
        if max_tokens:
            body["generationConfig"]["maxOutputTokens"] = max_tokens
        if system_prompt:
            body["systemInstruction"] = {
                "parts": [{"text": system_prompt}]
            }
        if tools:
            body["tools"] = tools

        try:
            resp = await client.post(url, json=body)
            resp.raise_for_status()
            data = resp.json()
            return self._parse_gemini_response(data)
        except Exception as e:
            logger.error(f"Gemini API request failed: {e}")
            return AIResponse(
                content=f"Errore nella chiamata a Gemini: {str(e)}",
                finish_reason="error",
                provider_name="gemini",
            )

    def _parse_gemini_response(self, data: Dict[str, Any]) -> AIResponse:
        content_text = ""
        tool_calls: List[ToolCall] = []
        candidates = data.get("candidates", [])
        finish_reason = "stop"

        if candidates:
            cand = candidates[0]
            finish_reason = cand.get("finishReason", "stop").lower()
            content = cand.get("content", {})
            parts = content.get("parts", [])

            for part in parts:
                if "text" in part:
                    content_text += part["text"]
                if "functionCall" in part:
                    fc = part["functionCall"]
                    tool_calls.append(
                        ToolCall(
                            id=f"call_{uuid.uuid4().hex[:8]}",
                            name=fc.get("name", ""),
                            arguments=fc.get("args", {}),
                        )
                    )

        if tool_calls and finish_reason in ("stop", ""):
            finish_reason = "tool_calls"

        return AIResponse(
            content=content_text if content_text else None,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            provider_name="gemini",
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
        # Fallback to chat completion chunking for stream_chat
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
