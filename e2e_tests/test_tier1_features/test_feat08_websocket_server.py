"""Feature 8: WebSocket Audio & Control Server (T1-WSA) Test Cases."""
import pytest
import websockets
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.helpers.audio_utils import generate_pcm_silence, generate_pcm_sine_wave


@pytest.mark.tier1
async def test_ws_auth_handshake(backend_server: E2EBackendServer):
    """E2E-T1-WSA-01: WebSocket Connection Handshake and Token Authentication."""
    # Invalid token rejection test
    bad_url = f"{backend_server.ws_base_url}/api/call/ws/test_bad_auth?token=invalid_token"
    invalid_status = getattr(websockets.exceptions, 'InvalidStatus', websockets.exceptions.InvalidStatusCode)
    with pytest.raises((invalid_status, websockets.exceptions.InvalidStatusCode, websockets.exceptions.ConnectionClosed)):
        async with websockets.connect(bad_url) as ws:
            await ws.recv()


@pytest.mark.tier1
async def test_ws_call_start_and_call_ready(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T1-WSA-02: call_start and call_ready Control Frame Protocol."""
    call_id = "ws_test_start_ready"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)

    ready_frame = await android_client.wait_for_frame("call_ready", timeout=5.0)
    assert ready_frame["type"] == "call_ready"
    assert ready_frame["call_id"] == call_id
    assert "session_id" in ready_frame
    assert "initial_prompt" in ready_frame
    await android_client.hang_up()


@pytest.mark.tier1
async def test_ws_pcm_audio_exchange(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T1-WSA-03: Bidirectional Binary PCM Audio Frame Exchange."""
    call_id = "ws_test_audio_pcm"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.send_audio_config(sample_rate=16000, chunk_size=1024)

    # Send 5 chunks of 1024 bytes (160ms audio)
    audio_buffer = generate_pcm_sine_wave(frequency_hz=440.0, duration_ms=160)
    chunks = [audio_buffer[i : i + 1024] for i in range(0, len(audio_buffer), 1024)]
    for chunk in chunks:
        await android_client.send_pcm_audio(chunk)

    # Allow roundtrip
    import asyncio
    await asyncio.sleep(0.2)
    assert len(android_client.received_audio_chunks) >= 1
    await android_client.hang_up()


@pytest.mark.tier1
async def test_ws_transcription_streaming(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T1-WSA-04: Real-Time Transcription Text Frame Streaming."""
    call_id = "ws_test_transcript"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.send_user_transcript("Che ore sono?", is_final=True)
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)

    assert reply["type"] == "transcription"
    assert reply["sender"] == "assistant"
    assert reply["is_final"] is True
    await android_client.hang_up()


@pytest.mark.tier1
async def test_ws_clean_call_termination(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T1-WSA-05: Clean Call Termination via call_end."""
    call_id = "ws_test_clean_termination"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.hang_up(reason="user_hangup")
    assert android_client.is_connected is False
