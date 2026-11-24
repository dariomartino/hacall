"""Genuine in-process Uvicorn server launcher for E2E tests running backend.src.main."""
import asyncio
import json
import logging
from pathlib import Path
import socket
import sys
import time
from typing import Any, Dict, List, Optional
import uuid

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

# Ensure local staged backend package is prioritized in sys.path
backend_dir = str(Path(__file__).resolve().parents[2] / "backend")
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

# Import the REAL production deliverable from backend.src
import src.main as backend_main
from src.main import app as real_app
from src.ha_client import MockHAClient
from src.fcm_sender import MockFCMSender
from src.ai_providers.factory import register_custom_provider
from src.ai_providers.mock_provider import MockAIProvider
from src.models import (
    ActionDefinition,
    ActionExecutionState,
    AddonConfigUpdate,
    AIPromptTemplate,
    AIResponse,
    ChatMessage,
    ChatRole,
    ConditionOperator,
    Priority,
    ServiceCallRequest,
    ToolCall,
    TriggerCondition,
    TriggerRule,
    TriggerRuleCreate,
    TriggerRuleUpdate,
)
from src.tool_mapper import parse_tool_call
from src.trigger_engine import TriggerEngine
from e2e_tests.fixtures.mock_ai_controller import MockAIController, ChatMessage as ControllerChatMessage
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Non-intrusive runtime hook for TriggerEngine duration scaling
# ---------------------------------------------------------------------------
_orig_duration_worker = TriggerEngine._duration_worker


async def _patched_duration_worker(self, rule: TriggerRule, duration_seconds: int, context: Dict[str, Any]) -> None:
    scale = getattr(real_app.state, "duration_scale", getattr(self, "duration_scale", 1.0))
    effective_duration = duration_seconds * scale
    return await _orig_duration_worker(self, rule, effective_duration, context)


TriggerEngine._duration_worker = _patched_duration_worker


def find_free_port() -> int:
    """Finds an available ephemeral port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------------------
# Test Adapters bridging backend singletons to E2E fixtures
# ---------------------------------------------------------------------------
class E2EFCMSender(MockFCMSender):
    """Bridges backend FCMSender calls to the E2E MockFCMReceiver."""

    def __init__(self, fcm_receiver: MockFCMReceiver):
        super().__init__()
        self.fcm_receiver = fcm_receiver

    async def send_incoming_call_push(self, *args, **kwargs):
        res = await super().send_incoming_call_push(*args, **kwargs)
        if self.last_push:
            self.fcm_receiver.on_send({"data": self.last_push})
        return res


class E2EAIProvider(MockAIProvider):
    """Bridges backend AIProvider chat turns to the E2E MockAIController with natural fallback to MockAIProvider native tool mapping."""

    def __init__(self, controller: MockAIController):
        super().__init__()
        self.controller = controller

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

        # 1. Forward to MockAIController (for tests explicitly configuring scripted triggers)
        chat_msgs = []
        for m in messages:
            role_str = m.role.value if hasattr(m.role, "value") else str(m.role)
            chat_msgs.append(ControllerChatMessage(role=role_str, content=m.content or ""))

        resp = await self.controller.handle_turn(chat_msgs)
        if resp.tool_calls:
            tool_calls = []
            for tc in resp.tool_calls:
                tool_calls.append(
                    ToolCall(
                        id=tc.id or f"tc_{uuid.uuid4().hex[:6]}",
                        name=tc.name,
                        arguments=tc.arguments,
                    )
                )
            return AIResponse(
                content=resp.content,
                tool_calls=tool_calls,
                finish_reason="tool_calls",
                provider_name="mock",
            )

        if self.controller.canned_responses:
            last_user_msg = ""
            for m in reversed(chat_msgs):
                if m.role == "user":
                    last_user_msg = m.content.lower()
                    break
            for kw in self.controller.canned_responses:
                if kw in last_user_msg:
                    return AIResponse(
                        content=resp.content,
                        tool_calls=[],
                        finish_reason="stop",
                        provider_name="mock",
                    )

        # 2. Delegate to MockAIProvider native tool mapping & dialogue simulation
        return await super().chat(
            messages=messages,
            tools=tools,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )


class E2EBackendServer:
    """Manages an in-process Uvicorn ASGI server running backend.src.main with genuine routes."""

    def __init__(
        self,
        ha_adapter: Optional[MockHAServerAdapter] = None,
        fcm_receiver: Optional[MockFCMReceiver] = None,
        ai_controller: Optional[MockAIController] = None,
        host: str = "127.0.0.1",
        port: Optional[int] = None,
    ):
        self.host = host
        self.port = port or find_free_port()
        self.ha_adapter = ha_adapter or MockHAServerAdapter()
        self.fcm_receiver = fcm_receiver or MockFCMReceiver()
        self.ai_controller = ai_controller or MockAIController()
        self.app = real_app
        self.server: Optional[uvicorn.Server] = None
        self._server_task: Optional[asyncio.Task] = None
        self.base_url = f"http://{self.host}:{self.port}"
        self.ws_base_url = f"ws://{self.host}:{self.port}"
        self.fcm_sender: Optional[E2EFCMSender] = None
        self.mock_ai_provider: Optional[E2EAIProvider] = None

    async def start(self) -> None:
        """Starts Uvicorn server running the genuine backend deliverable with unmodified route handlers."""
        # Initialize and wire genuine backend singletons
        backend_ha = MockHAClient()
        self.ha_adapter.attach_backend_client(backend_ha)
        backend_main.ha_client = backend_ha

        self.fcm_sender = E2EFCMSender(self.fcm_receiver)
        backend_main.fcm_sender = self.fcm_sender

        # Initialize TriggerEngine with attached MockHAClient
        trigger_eng = TriggerEngine(backend_ha)
        trigger_eng.duration_scale = 0.0
        trigger_eng.on_trigger(backend_main.handle_trigger_fired)
        for rule in backend_main.get_dario_preconfigured_triggers():
            trigger_eng.register_rule(rule)
        backend_main.trigger_engine = trigger_eng

        # Connect HA client
        await backend_ha.connect()

        # Initialize E2E AI provider
        self.mock_ai_provider = E2EAIProvider(self.ai_controller)
        register_custom_provider(self.mock_ai_provider)

        # Expose singletons on app.state
        self.app.state.ha_client = backend_ha
        self.app.state.fcm_sender = self.fcm_sender
        self.app.state.trigger_engine = trigger_eng
        self.app.state.call_manager = backend_main.call_manager
        self.app.state.mock_ai_provider = self.mock_ai_provider
        self.app.state.ai_provider = self.mock_ai_provider
        self.app.state.duration_scale = 0.0

        # Start genuine Uvicorn server running unmodified real_app routes
        config = uvicorn.Config(
            app=self.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            loop="asyncio",
        )
        self.server = uvicorn.Server(config=config)
        self._server_task = asyncio.create_task(self.server.serve())

        retries = 60
        while not self.server.started and retries > 0:
            await asyncio.sleep(0.05)
            retries -= 1

        if not self.server.started:
            raise RuntimeError(f"Backend server failed to bind to {self.base_url}")
        logger.info(f"Genuine Backend Server running at {self.base_url}")

    async def stop(self) -> None:
        """Gracefully shuts down the background server."""
        register_custom_provider(None)
        if self.server:
            self.server.should_exit = True
            if self._server_task:
                await self._server_task
        if backend_main.ha_client:
            await backend_main.ha_client.disconnect()
        logger.info("Genuine Backend Server stopped.")
