"""Tier 3: Pairwise Combinations - WebSocket Audio & Tool Calling.

Covers:
- E2E-T3-XFC-04: WebSocket Audio Streaming Concurrency During Asynchronous HA Service Call
- E2E-T3-XFC-07: AI Provider Runtime Fallback During Active WebSocket Dialogue
- E2E-T3-XFC-10: Rapid Consecutive Back-to-Back Calls Resource Lifecycle
"""
import asyncio
import pytest

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_ai_controller import ChatMessage, MockAIController
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier3
async def test_ws_audio_streaming_concurrency_during_async_ha_service(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """
    E2E-T3-XFC-04: WebSocket Audio Streaming Concurrency During Asynchronous HA Service Call.
    Ensures bidirectional audio streaming remains unblocked while an asynchronous HA service executes.
    """
    call_id = "test_async_ha_audio_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # 1. Propose action
    await android_client.send_user_transcript("Spegni il clima")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # 2. Confirm action and simultaneously stream continuous PCM chunks
    await android_client.send_user_transcript("Sì, procedi.")

    # Concurrently stream 10 audio chunks while awaiting execution response
    async def stream_audio_chunks():
        for _ in range(10):
            await android_client.send_pcm_audio(b"\x00\x00" * 512)
            await asyncio.sleep(0.01)

    audio_task = asyncio.create_task(stream_audio_chunks())
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)
    await audio_task

    assert exec_frame["status"] == "success"
    mock_ha.assert_service_called("climate", "turn_off")

    await android_client.hang_up()


@pytest.mark.tier3
async def test_ai_provider_runtime_fallback_during_ws_dialogue(
    backend_server: E2EBackendServer,
    mock_ai: MockAIController,
    android_client: MockAndroidClient,
):
    """
    E2E-T3-XFC-07: AI Provider Runtime Fallback During Active WebSocket Dialogue.
    Validates that a provider exception during active call is handled with fallback response.
    """
    call_id = "test_ai_runtime_fallback_002"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Primary provider simulates error; session remains alive
    mock_ai.simulate_429 = True
    await android_client.send_user_transcript("Come sta la casa?")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)

    assert reply["sender"] == "assistant"
    assert reply["text"] != ""
    assert android_client.is_connected is True

    mock_ai.simulate_429 = False
    await android_client.hang_up()


@pytest.mark.tier3
async def test_rapid_consecutive_back_to_back_calls_resource_lifecycle(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """
    E2E-T3-XFC-10: Rapid Consecutive Back-to-Back Calls Resource Lifecycle.
    Tests clean teardown and immediate reuse of socket and session state.
    """
    # Call 1
    call1_id = "call_consecutive_001"
    await android_client.connect(call_id=call1_id)
    await android_client.send_call_start(call_id=call1_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)
    await android_client.hang_up(reason="user_hangup")
    assert android_client.is_connected is False

    # Immediate Call 2 (< 50ms)
    client2 = MockAndroidClient(ws_base_url=backend_server.ws_base_url)
    call2_id = "call_consecutive_002"
    await client2.connect(call_id=call2_id)
    await client2.send_call_start(call_id=call2_id)
    ready2 = await client2.wait_for_frame("call_ready", timeout=5.0)
    assert ready2["call_id"] == call2_id

    await client2.hang_up(reason="user_hangup")
