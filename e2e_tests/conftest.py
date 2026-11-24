"""Global pytest fixtures for E2E test track."""
import asyncio
import os
from pathlib import Path
import sys
from typing import AsyncGenerator
import httpx
import pytest

# Prioritize local staged backend package in sys.path
backend_dir = str(Path(__file__).resolve().parent.parent / "backend")
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

# Ensure offline mock mode
os.environ["MOCK_MODE"] = "true"
os.environ["DEFAULT_AI_PROVIDER"] = "mock"

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_ai_controller import MockAIController
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.fixture(scope="session")
def event_loop():
    """Session-level asyncio event loop for async fixtures and tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
async def backend_server() -> AsyncGenerator[E2EBackendServer, None]:
    """Launches the in-process ephemeral Uvicorn server for E2E testing."""
    ha_adapter = MockHAServerAdapter()
    fcm_receiver = MockFCMReceiver()
    ai_controller = MockAIController()

    server = E2EBackendServer(
        ha_adapter=ha_adapter,
        fcm_receiver=fcm_receiver,
        ai_controller=ai_controller,
    )
    await server.start()
    yield server
    await server.stop()


@pytest.fixture
def mock_ha(backend_server: E2EBackendServer) -> MockHAServerAdapter:
    """Provides access to the mock Home Assistant state adapter."""
    backend_server.ha_adapter.reset()
    return backend_server.ha_adapter


@pytest.fixture
def mock_fcm(backend_server: E2EBackendServer) -> MockFCMReceiver:
    """Provides access to captured FCM VoIP push notifications."""
    backend_server.fcm_receiver.clear()
    return backend_server.fcm_receiver


@pytest.fixture
def mock_ai(backend_server: E2EBackendServer) -> MockAIController:
    """Provides control over mock AI provider dialogue and tool triggers."""
    backend_server.ai_controller.reset()
    return backend_server.ai_controller


@pytest.fixture
async def rest_client(backend_server: E2EBackendServer) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Provides an asynchronous HTTP client connected to the backend server."""
    async with httpx.AsyncClient(base_url=backend_server.base_url, timeout=10.0) as client:
        yield client


@pytest.fixture
def android_client(backend_server: E2EBackendServer) -> MockAndroidClient:
    """Provides an async WebSocket client emulating the Android VoIP client."""
    return MockAndroidClient(ws_base_url=backend_server.ws_base_url)

@pytest.fixture(autouse=True)
def clean_test_state(backend_server: E2EBackendServer):
    """Automatically resets all mock controllers, receivers, and config before and after every test."""
    backend_server.ha_adapter.reset()
    backend_server.fcm_receiver.clear()
    backend_server.ai_controller.reset()
    if backend_server.mock_ai_provider:
        backend_server.mock_ai_provider.clear()
    te = getattr(backend_server.app.state, "trigger_engine", None)
    import src.main as backend_main
    if te:
        preconfigured_ids = {r.id for r in backend_main.get_dario_preconfigured_triggers()}
        for rid in list(te.rules.keys()):
            if rid not in preconfigured_ids:
                te.unregister_rule(rid)
        te._last_triggered_monotonic.clear()
        te._condition_met_since.clear()
        te.condition_start_times.clear()
        for task in list(te._duration_tasks.values()):
            task.cancel()
        te._duration_tasks.clear()
        for rule in te.rules.values():
            rule.last_triggered_at = None
    backend_main.config.default_ai_provider = "mock"
    backend_main.config.is_mock_mode = True
    yield
    backend_server.ha_adapter.reset()
    backend_server.fcm_receiver.clear()
    backend_server.ai_controller.reset()
    if backend_server.mock_ai_provider:
        backend_server.mock_ai_provider.clear()
    if te:
        preconfigured_ids = {r.id for r in backend_main.get_dario_preconfigured_triggers()}
        for rid in list(te.rules.keys()):
            if rid not in preconfigured_ids:
                te.unregister_rule(rid)
        te._last_triggered_monotonic.clear()
        te._condition_met_since.clear()
        te.condition_start_times.clear()
        for task in list(te._duration_tasks.values()):
            task.cancel()
        te._duration_tasks.clear()
        for rule in te.rules.values():
            rule.last_triggered_at = None
    backend_main.config.default_ai_provider = "mock"
    backend_main.config.is_mock_mode = True