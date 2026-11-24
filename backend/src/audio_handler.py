"""Audio streaming handler and mock implementations for 16kHz PCM audio."""

from abc import ABC, abstractmethod
from typing import AsyncGenerator, Dict, List, Optional

# Audio Format Constants
SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # 16-bit
CHUNK_SIZE = 1024  # bytes (512 samples = 32ms)
ENCODING = "pcm_s16le"


class AudioHandlerBase(ABC):
    """Abstract interface for audio capture, transcription, and synthesis."""

    @abstractmethod
    async def process_pcm_chunk(
        self, call_id: str, chunk: bytes
    ) -> Optional[str]:
        """Process incoming PCM audio chunk from microphone."""
        pass

    @abstractmethod
    async def synthesize_speech(self, text: str) -> AsyncGenerator[bytes, None]:
        """Synthesize text into a stream of 1024-byte PCM chunks."""
        pass


class MockAudioHandler(AudioHandlerBase):
    """Deterministic audio handler for offline self-contained testing."""

    def __init__(self):
        self.received_chunks: Dict[str, List[bytes]] = {}

    async def process_pcm_chunk(
        self, call_id: str, chunk: bytes
    ) -> Optional[str]:
        if call_id not in self.received_chunks:
            self.received_chunks[call_id] = []
        self.received_chunks[call_id].append(chunk)
        return None

    async def synthesize_speech(self, text: str) -> AsyncGenerator[bytes, None]:
        """Yield 4 simulated 1024-byte chunks of PCM audio."""
        chunk = b"\x00" * CHUNK_SIZE
        for _ in range(4):
            yield chunk

    def clear(self) -> None:
        self.received_chunks.clear()
