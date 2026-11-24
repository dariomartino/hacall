"""Abstract base class and contract for all AI providers."""

from abc import ABC, abstractmethod
from typing import Any, AsyncGenerator, Dict, List, Optional
from src.models import ActionDefinition, AIResponse, AIStreamChunk, ChatMessage


class AIProvider(ABC):
    """Abstract Base Class for swappable conversational AI providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique provider identifier ('gemini', 'openai', 'claude', 'local', 'mock')."""
        pass

    @abstractmethod
    def supports_audio_input(self) -> bool:
        """Returns True if provider natively ingests raw audio stream."""
        pass

    @abstractmethod
    def supports_audio_output(self) -> bool:
        """Returns True if provider natively generates raw audio stream."""
        pass

    @abstractmethod
    def supports_tool_calling(self) -> bool:
        """Returns True if provider supports tool/function calling."""
        pass

    @abstractmethod
    def format_tools(self, actions: List[ActionDefinition]) -> List[Dict[str, Any]]:
        """Converts Home Assistant ActionDefinitions into provider-specific tool schemas."""
        pass

    @abstractmethod
    async def chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AIResponse:
        """Executes a complete chat completion turn."""
        pass

    @abstractmethod
    async def stream_chat(
        self,
        messages: List[ChatMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs: Any,
    ) -> AsyncGenerator[AIStreamChunk, None]:
        """Streams chat completion tokens and tool calls incrementally."""
        pass
