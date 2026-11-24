"""Pytest fixtures for HA Voice Call backend."""

import json
from pathlib import Path
from typing import AsyncGenerator
import pytest
import pytest_asyncio
import httpx
from httpx import ASGITransport
from starlette.testclient import TestClient

from src.action_executor import ActionExecutor
from src.audio_handler import MockAudioHandler
from src.call_manager import CallManager
from src.fcm_sender import MockFCMSender
from src.ha_client import MockHAClient
from src.main import app
from src.trigger_engine import TriggerEngine


@pytest.fixture
def mock_ha_client() -> MockHAClient:
    """Fixture providing a clean MockHAClient instance."""
    client = MockHAClient()
    client.reset()
    return client


@pytest.fixture
def trigger_engine(mock_ha_client: MockHAClient) -> TriggerEngine:
    """Fixture providing a TriggerEngine connected to MockHAClient."""
    return TriggerEngine(mock_ha_client)


@pytest.fixture
def call_manager() -> CallManager:
    """Fixture providing a clean CallManager instance."""
    cm = CallManager()
    cm.clear()
    return cm


@pytest.fixture
def mock_audio_handler() -> MockAudioHandler:
    """Fixture providing a clean MockAudioHandler instance."""
    ah = MockAudioHandler()
    ah.clear()
    return ah


@pytest.fixture
def mock_fcm_sender() -> MockFCMSender:
    """Fixture providing a clean MockFCMSender instance."""
    fcm = MockFCMSender()
    fcm.clear()
    return fcm


@pytest.fixture
def action_executor(mock_ha_client: MockHAClient) -> ActionExecutor:
    """Fixture providing an ActionExecutor bound to MockHAClient."""
    return ActionExecutor(mock_ha_client)


@pytest.fixture
def sync_test_client() -> TestClient:
    """Synchronous TestClient for Starlette/FastAPI WebSocket testing."""
    return TestClient(app)


@pytest.fixture
def temp_options_file(tmp_path: Path):
    """Fixture factory to write a temporary options.json file."""
    def _create(options_dict: dict) -> Path:
        file_path = tmp_path / "options.json"
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(options_dict, f)
        return file_path
    return _create


@pytest_asyncio.fixture
async def async_client() -> AsyncGenerator[httpx.AsyncClient, None]:
    """Fixture providing an async HTTP client for FastAPI endpoints."""
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
