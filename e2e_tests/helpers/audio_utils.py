"""Synthetic audio generation and analysis utilities for E2E tests."""
import math
import struct
from typing import List


def generate_pcm_silence(duration_ms: int = 1000, sample_rate: int = 16000) -> bytes:
    """Generates silent PCM 16-bit linear mono audio (zero amplitude)."""
    num_samples = int(sample_rate * (duration_ms / 1000.0))
    return b"\x00\x00" * num_samples


def generate_pcm_sine_wave(
    frequency_hz: float = 440.0,
    duration_ms: int = 1000,
    sample_rate: int = 16000,
    amplitude: float = 0.5,
) -> bytes:
    """
    Generates a pure sine wave in 16-bit signed little-endian PCM format (16kHz mono).
    """
    num_samples = int(sample_rate * (duration_ms / 1000.0))
    max_amp = 32767.0 * min(max(amplitude, 0.0), 1.0)
    buffer = bytearray()
    for i in range(num_samples):
        val = int(max_amp * math.sin(2.0 * math.pi * frequency_hz * (i / sample_rate)))
        buffer.extend(struct.pack("<h", val))
    return bytes(buffer)


def calculate_pcm_rms(pcm_bytes: bytes) -> float:
    """Calculates RMS (Root Mean Square) energy of 16-bit signed PCM buffer."""
    if len(pcm_bytes) < 2:
        return 0.0
    num_samples = len(pcm_bytes) // 2
    samples = struct.unpack(f"<{num_samples}h", pcm_bytes[: num_samples * 2])
    sum_squares = sum(s * s for s in samples)
    return math.sqrt(sum_squares / num_samples)


def split_into_chunks(pcm_bytes: bytes, chunk_size: int = 1024) -> List[bytes]:
    """Splits a PCM buffer into fixed-size byte chunks (default 1024 bytes = 512 samples = 32ms)."""
    return [pcm_bytes[i : i + chunk_size] for i in range(0, len(pcm_bytes), chunk_size)]
