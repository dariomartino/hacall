"""Deterministic Mock AI Provider for offline testing and self-contained pipelines."""

import asyncio
import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional
import uuid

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


class MockAIProvider(AIProvider):
    """Deterministic mock provider simulating conversational AI, native tool mapping, and confirmations."""

    def __init__(
        self,
        audio_input: bool = False,
        audio_output: bool = False,
        stream_delay: float = 0.0,
    ):
        self._audio_input = audio_input
        self._audio_output = audio_output
        self.stream_delay = stream_delay
        self.response_queue: List[AIResponse] = []
        self.tool_triggers: Dict[str, ToolCall] = {}
        self.canned_responses: Dict[str, str] = {}
        self.recorded_messages: List[List[ChatMessage]] = []
        self.recorded_tool_calls: List[ToolCall] = []

    @property
    def name(self) -> str:
        return "mock"

    def supports_audio_input(self) -> bool:
        return self._audio_input

    def supports_audio_output(self) -> bool:
        return self._audio_output

    def supports_tool_calling(self) -> bool:
        return True

    def set_responses(self, responses: List[AIResponse]) -> None:
        """Queue pre-programmed deterministic responses for test scenarios."""
        self.response_queue.extend(responses)

    def set_tool_trigger(self, user_utterance_keyword: str, function_name: str, arguments: Dict[str, Any]) -> None:
        """Register a keyword trigger that returns a specific tool call."""
        self.tool_triggers[user_utterance_keyword.lower()] = ToolCall(
            name=function_name,
            arguments=arguments,
        )

    def set_scripted_response(self, user_utterance_keyword: str, ai_reply: str) -> None:
        """Register a canned reply for a user keyword."""
        self.canned_responses[user_utterance_keyword.lower()] = ai_reply

    def clear(self) -> None:
        """Reset queues, triggers, and interaction logs."""
        self.response_queue.clear()
        self.tool_triggers.clear()
        self.canned_responses.clear()
        self.recorded_messages.clear()
        self.recorded_tool_calls.clear()

    def format_tools(self, actions: List[ActionDefinition]) -> List[Dict[str, Any]]:
        tools = []
        for action in actions:
            clean_name = action.service.replace(".", "__")
            properties: Dict[str, Any] = {}
            if action.target_entities:
                properties["entity_id"] = {
                    "type": "string",
                    "enum": action.target_entities,
                    "description": "ID entità Home Assistant target",
                }
            if "temperature" in action.service_data or action.service == "climate.set_temperature":
                properties["temperature"] = {
                    "type": "number",
                    "description": "Temperatura desiderata in Celsius",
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
                "original_action_id": action.id,
            })
        return tools

    def _generate_rule_based_response(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> AIResponse:
        """Native tool mapping and dialogue simulation for home automation voice commands."""
        last_user_msg = ""
        for m in reversed(messages):
            role_val = m.role.value if hasattr(m.role, "value") else str(m.role)
            if role_val in ("user", ChatRole.USER) and m.content:
                last_user_msg = m.content.strip().lower()
                break

        # 1. Configured Tool Triggers
        for kw, tc in self.tool_triggers.items():
            if kw in last_user_msg:
                call_obj = ToolCall(
                    id=f"tc_{uuid.uuid4().hex[:6]}",
                    name=tc.name,
                    arguments=dict(tc.arguments),
                )
                self.recorded_tool_calls.append(call_obj)
                return AIResponse(
                    content="Procedo con l'operazione richiesta.",
                    tool_calls=[call_obj],
                    finish_reason="tool_calls",
                    provider_name="mock",
                )

        # 2. Configured Canned Responses
        for kw, reply in self.canned_responses.items():
            if kw in last_user_msg:
                return AIResponse(
                    content=reply,
                    tool_calls=[],
                    finish_reason="stop",
                    provider_name="mock",
                )

        # 3. Dynamic Tool Mapping from provided or default tools
        default_fallback_tools = [
            {"function": {"name": "climate__turn_off", "parameters": {"properties": {"entity_id": {"enum": ["climate.gree_ac_sala_sala"]}}}}},
            {"function": {"name": "alarm_control_panel__arm_away", "parameters": {"properties": {"entity_id": {"enum": ["alarm_control_panel.casa"]}}}}},
            {"function": {"name": "cover__close_cover", "parameters": {"properties": {"entity_id": {"enum": ["cover.serranda_sala_grande"]}}}}},
            {"function": {"name": "switch__turn_off", "parameters": {"properties": {"entity_id": {"enum": ["switch.elettrovalvola_generale"]}}}}},
        ]
        effective_tools = tools if tools else default_fallback_tools
        if effective_tools:
            # Map tools by function name and entity
            available_tools: List[Dict[str, Any]] = [t.get("function", t) for t in effective_tools]

            # A. Dual tool call: Night intrusion (alarm + lights)
            if "luci" in last_user_msg and "allarme" in last_user_msg:
                alarm_tool = next((t for t in available_tools if "alarm" in t.get("name", "")), None)
                light_tool = next((t for t in available_tools if "light" in t.get("name", "")), None)
                tool_calls = []
                if alarm_tool:
                    entities = alarm_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    eid = entities[0] if entities else "alarm_control_panel.casa"
                    name = alarm_tool.get("name", "alarm_control_panel__arm_home")
                    if "trigger" in name:
                        name = "alarm_control_panel__arm_home"  # arm home or trigger
                    tool_calls.append(ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name=name, arguments={"entity_id": eid}))
                if light_tool:
                    entities = light_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    eid = entities[0] if entities else "light.corridoio"
                    tool_calls.append(ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name=light_tool.get("name", "light__turn_on"), arguments={"entity_id": eid}))
                if tool_calls:
                    self.recorded_tool_calls.extend(tool_calls)
                    return AIResponse(
                        content="Attivo subito l'allarme e accendo le luci!",
                        tool_calls=tool_calls,
                        finish_reason="tool_calls",
                        provider_name="mock",
                    )

            # B. Climate / AC turn off
            if any(w in last_user_msg for w in ["clima", "condizionatore", "spegnilo", "spegni clima"]):
                clima_tool = next((t for t in available_tools if "climate" in t.get("name", "") and "turn_off" in t.get("name", "")), None)
                if clima_tool:
                    entities = clima_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    target = "climate.gree_ac_sala_sala" if "climate.gree_ac_sala_sala" in entities else (entities[0] if entities else "climate.gree_ac_sala_sala")
                    tc = ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name=clima_tool["name"], arguments={"entity_id": target})
                    self.recorded_tool_calls.append(tc)
                    return AIResponse(
                        content="Procedo subito a spegnere il climatizzatore.",
                        tool_calls=[tc],
                        finish_reason="tool_calls",
                        provider_name="mock",
                    )

            # C. Thermostat / Radiator turn off
            if any(w in last_user_msg for w in ["termosifone", "valvola"]):
                rad_tool = next((t for t in available_tools if "climate" in t.get("name", "")), None)
                if rad_tool:
                    entities = rad_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    target = "climate.termosifone_sala" if "climate.termosifone_sala" in entities else (entities[0] if entities else "climate.termosifone_sala")
                    tc = ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name="climate__turn_off", arguments={"entity_id": target})
                    self.recorded_tool_calls.append(tc)
                    return AIResponse(
                        content="Spengo la valvola termostatica per evitare sprechi.",
                        tool_calls=[tc],
                        finish_reason="tool_calls",
                        provider_name="mock",
                    )

            # D. Covers / Shutters close
            if any(w in last_user_msg for w in ["serranda", "serrande", "chiudi tutte"]):
                cover_tool = next((t for t in available_tools if "cover" in t.get("name", "")), None)
                if cover_tool:
                    entities = cover_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    target = "cover.serranda_sala_grande" if ("sala" in last_user_msg or "grande" in last_user_msg) else (entities[0] if entities else "group.tutte_le_serrande")
                    tc = ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name="cover__close_cover", arguments={"entity_id": target})
                    self.recorded_tool_calls.append(tc)
                    return AIResponse(
                        content="Chiudo subito la serranda.",
                        tool_calls=[tc],
                        finish_reason="tool_calls",
                        provider_name="mock",
                    )

            # E. Electrovalve / Flood emergency cutoff
            if any(w in last_user_msg for w in ["elettrovalvola", "acqua", "allagamento"]):
                switch_tool = next((t for t in available_tools if "switch" in t.get("name", "")), None)
                if switch_tool:
                    entities = switch_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    target = "switch.elettrovalvola_generale" if "switch.elettrovalvola_generale" in entities else (entities[0] if entities else "switch.elettrovalvola_generale")
                    tc = ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name=switch_tool["name"], arguments={"entity_id": target})
                    self.recorded_tool_calls.append(tc)
                    return AIResponse(
                        content="Chiudo immediatamente l'elettrovalvola generale dell'acqua!",
                        tool_calls=[tc],
                        finish_reason="tool_calls",
                        provider_name="mock",
                    )

            # F. Irrigation shutoff
            if any(w in last_user_msg for w in ["irrigazione"]):
                switch_tool = next((t for t in available_tools if "switch" in t.get("name", "")), None)
                if switch_tool:
                    entities = switch_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    target = "switch.irrigazione_piante_nord" if "switch.irrigazione_piante_nord" in entities else (entities[0] if entities else "switch.irrigazione_piante_nord")
                    tc = ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name=switch_tool["name"], arguments={"entity_id": target})
                    self.recorded_tool_calls.append(tc)
                    return AIResponse(
                        content="Interrompo il ciclo di irrigazione.",
                        tool_calls=[tc],
                        finish_reason="tool_calls",
                        provider_name="mock",
                    )

            # G. Alarmo arm away
            if any(w in last_user_msg for w in ["allarme"]):
                alarm_tool = next((t for t in available_tools if "alarm" in t.get("name", "")), None)
                if alarm_tool:
                    entities = alarm_tool.get("parameters", {}).get("properties", {}).get("entity_id", {}).get("enum", [])
                    target = "alarm_control_panel.casa" if "alarm_control_panel.casa" in entities else (entities[0] if entities else "alarm_control_panel.casa")
                    tc = ToolCall(id=f"tc_{uuid.uuid4().hex[:6]}", name=alarm_tool["name"], arguments={"entity_id": target})
                    self.recorded_tool_calls.append(tc)
                    return AIResponse(
                        content="Richiedo inserimento allarme totale Casa. Confermi l'operazione?",
                        tool_calls=[tc],
                        finish_reason="tool_calls",
                        provider_name="mock",
                    )

        # 4. Verbal Confirmation Tokens
        if any(w in last_user_msg for w in ["sì", "si", "confermo", "procedi", "fallo"]):
            return AIResponse(
                content="Perfetto, confermato. Procedo con l'operazione.",
                tool_calls=[],
                finish_reason="stop",
                provider_name="mock",
            )

        if any(w in last_user_msg for w in ["no", "annulla", "non farlo", "lascia stare"]):
            return AIResponse(
                content="D'accordo, operazione annullata.",
                tool_calls=[],
                finish_reason="stop",
                provider_name="mock",
            )

        return AIResponse(
            content="Ricevuto Dario, c'è altro che posso fare per la casa?",
            tool_calls=[],
            finish_reason="stop",
            provider_name="mock",
        )

    async def chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AIResponse:
        self.recorded_messages.append(list(messages))
        if self.response_queue:
            resp = self.response_queue.pop(0)
            if resp.tool_calls:
                self.recorded_tool_calls.extend(resp.tool_calls)
            return resp
        return self._generate_rule_based_response(messages, tools)

    async def stream_chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AsyncGenerator[AIStreamChunk, None]:
        full_response = await self.chat(
            messages=messages,
            tools=tools,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )

        content = full_response.content or ""
        tokens = content.split(" ")
        for i, token in enumerate(tokens):
            chunk_text = token + (" " if i < len(tokens) - 1 else "")
            if self.stream_delay > 0:
                await asyncio.sleep(self.stream_delay)
            yield AIStreamChunk(
                delta_content=chunk_text,
                delta_tool_calls=None,
                is_final=False,
            )

        if full_response.tool_calls:
            yield AIStreamChunk(
                delta_content=None,
                delta_tool_calls=full_response.tool_calls,
                is_final=True,
                finish_reason=full_response.finish_reason or "tool_calls",
            )
        else:
            yield AIStreamChunk(
                delta_content=None,
                delta_tool_calls=None,
                is_final=True,
                finish_reason=full_response.finish_reason or "stop",
            )
