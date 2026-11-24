"""Mock AI provider controller and scripted turn manager for E2E tests."""
import asyncio
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ChatMessage:
    role: str  # "system", "user", "assistant", "tool"
    content: str
    tool_calls: Optional[List[Dict[str, Any]]] = None


@dataclass
class ToolCall:
    name: str
    arguments: Dict[str, Any]
    id: Optional[str] = None


@dataclass
class ChatResponse:
    content: str
    tool_calls: List[ToolCall] = field(default_factory=list)


class MockAIController:
    """Controls simulated AI model responses and tool invocations for tests."""
    def __init__(self):
        self.canned_responses: Dict[str, str] = {}
        self.tool_triggers: Dict[str, ToolCall] = {}
        self.turn_history: List[Dict[str, Any]] = []
        self.simulate_429: bool = False
        self.simulate_timeout: bool = False

    def set_scripted_response(self, user_utterance_keyword: str, ai_reply: str) -> None:
        self.canned_responses[user_utterance_keyword.lower()] = ai_reply

    def set_tool_trigger(self, user_utterance_keyword: str, function_name: str, arguments: Dict[str, Any]) -> None:
        self.tool_triggers[user_utterance_keyword.lower()] = ToolCall(
            name=function_name,
            arguments=arguments
        )

    async def handle_turn(self, messages: List[ChatMessage]) -> ChatResponse:
        self.turn_history.append({"messages": messages})

        if self.simulate_429:
            raise RuntimeError("429 Too Many Requests: Quota Exceeded")
        if self.simulate_timeout:
            await asyncio.sleep(10.0)

        last_user_msg = ""
        for m in reversed(messages):
            if m.role == "user":
                last_user_msg = m.content.lower()
                break

        # Check tool trigger first
        for kw, tool_call in self.tool_triggers.items():
            if kw in last_user_msg:
                return ChatResponse(
                    content="Eseguo l'operazione richiesta.",
                    tool_calls=[tool_call]
                )

        # Check scripted response
        for kw, reply in self.canned_responses.items():
            if kw in last_user_msg:
                return ChatResponse(content=reply)

        return ChatResponse(content="Ho compreso la tua richiesta. Serve altro?")

    def reset(self) -> None:
        self.canned_responses.clear()
        self.tool_triggers.clear()
        self.turn_history.clear()
        self.simulate_429 = False
        self.simulate_timeout = False
