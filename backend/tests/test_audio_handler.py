"""Unit tests for Audio Handler and 16kHz PCM streaming parameters."""

import pytest
from src.audio_handler import (
    CHANNELS,
    CHUNK_SIZE,
    ENCODING,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    MockAudioHandler,
)


def test_audio_format_constants():
    assert SAMPLE_RATE == 16000
    assert CHANNELS == 1
    assert SAMPLE_WIDTH == 2
    assert CHUNK_SIZE == 1024
    assert ENCODING == "pcm_s16le"


@pytest.mark.asyncio
async def test_mock_audio_handler_synthesis(mock_audio_handler: MockAudioHandler):
    chunks = []
    async for chunk in mock_audio_handler.synthesize_speech("Test speech"):
        chunks.append(chunk)

    assert len(chunks) == 4
    for c in chunks:
        assert len(c) == 1024
        assert isinstance(c, bytes)


@pytest.mark.asyncio
async def test_mock_audio_handler_process_chunk(mock_audio_handler: MockAudioHandler):
    call_id = "test_audio_call_1"
    sample_chunk = b"\x01\x00" * 512  # 1024 bytes

    res = await mock_audio_handler.process_pcm_chunk(call_id, sample_chunk)
    assert res is None
    assert len(mock_audio_handler.received_chunks[call_id]) == 1
    assert mock_audio_handler.received_chunks[call_id][0] == sample_chunk
