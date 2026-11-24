"""Tier 5 Adversarial Hardening: Audio Streaming Boundaries & Frame Floods.

Stress-tests:
- E2E-T5-AUD-01: Zero-Length PCM Binary Buffer Over WebSocket
- E2E-T5-AUD-02: Odd Byte Length PCM Frame Transmission (1, 3, 1023 Bytes)
- E2E-T5-AUD-03: High-Frequency Audio Frame Flood (200 Chunks / 100ms)
- E2E-T5-AUD-04: Extreme Amplitude Overflow & Saturation Processing
"""
import asyncio
import pytest
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient


@pytest.mark.tier5
async def test_zero_length_pcm_binary_buffer(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T5-AUD-01: Zero-Length PCM Binary Buffer Over WebSocket."""
    call_id = "test_adv_audio_zero_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Transmit zero-length binary frame
    assert android_client.ws is not None
    await android_client.ws.send(b"")

    # Connection must survive without disconnect
    valid_pcm = b"\x00\x00" * 512
    await android_client.send_pcm_audio(valid_pcm)
    assert android_client.is_connected is True

    await android_client.hang_up()


@pytest.mark.tier5
async def test_odd_byte_length_pcm_buffers(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T5-AUD-02: Odd Byte Length PCM Frame Transmission (1, 3, 1023 Bytes)."""
    call_id = "test_adv_audio_odd_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    assert android_client.ws is not None
    # Send 1 byte, 3 bytes, 1023 bytes
    for odd_len in (1, 3, 1023):
        odd_chunk = b"\x7F" * odd_len
        await android_client.ws.send(odd_chunk)

    # Connection remains healthy and accepts standard 1024-byte chunk
    standard_pcm = b"\x00\x00" * 512
    await android_client.send_pcm_audio(standard_pcm)
    assert android_client.is_connected is True

    await android_client.hang_up()


@pytest.mark.tier5
async def test_high_frequency_audio_frame_flood(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T5-AUD-03: High-Frequency Audio Frame Flood (100 Chunks in rapid succession)."""
    call_id = "test_adv_audio_flood_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Flood 100 frames
    sample_chunk = b"\x00\x00" * 256
    assert android_client.ws is not None
    for _ in range(100):
        await android_client.ws.send(sample_chunk)

    await asyncio.sleep(0.1)
    # Ensure WebSocket server did not crash or disconnect
    assert android_client.is_connected is True

    await android_client.hang_up()


@pytest.mark.tier5
async def test_audio_saturation_processing(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T5-AUD-04: Audio Saturation / Full Scale Clipping (Max 0x7FFF / Min 0x8000)."""
    call_id = "test_adv_audio_sat_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Saturated PCM waveform alternating max positive and min negative 16-bit values
    saturated_chunk = (b"\xFF\x7F" + b"\x00\x80") * 256
    await android_client.send_pcm_audio(saturated_chunk)

    assert android_client.is_connected is True
    await android_client.hang_up()
