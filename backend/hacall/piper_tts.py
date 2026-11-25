"""TTS through Piper's own HTTP server (`python -m piper.http_server`).

Pipecat's PiperHttpTTSService imports the local `piper` package (GPL-3.0, ~34 MB) at module
load even though it only talks HTTP; this is the same request without that dependency.
"""
import struct
from collections.abc import AsyncGenerator, AsyncIterator

import aiohttp
from pipecat.frames.frames import CancelFrame, EndFrame, ErrorFrame, Frame, StartFrame, TTSStoppedFrame
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService

WAV_HEADER_MAX = 64 * 1024  # no data chunk by then: not a WAV we can play


def _wav_header(buf: bytes) -> tuple[int, int] | None:
    """(sample rate, offset of the PCM) once `buf` reaches the data chunk; None if it needs more.

    Walks the RIFF chunks, so extra ones (LIST, ...) are skipped. Raises ValueError unless the
    file is RIFF/WAVE with 16-bit mono PCM, the only audio the pipeline can play as is.
    """
    if len(buf) < 12:
        return None
    if buf[:4] != b"RIFF" or buf[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    pos, rate = 12, None
    while len(buf) >= pos + 8:
        chunk_id, size = buf[pos:pos + 4], int.from_bytes(buf[pos + 4:pos + 8], "little")
        if chunk_id == b"data":
            if rate is None:
                raise ValueError("data chunk before fmt")
            return rate, pos + 8  # the data size is ignored: a streaming server may not know it
        if len(buf) < pos + 8 + size:
            return None
        if chunk_id == b"fmt ":
            if size < 16:
                raise ValueError("short fmt chunk")
            fmt, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", buf, pos + 8)
            if (fmt, channels, bits) != (1, 1, 16):
                raise ValueError(f"need 16-bit mono PCM, got format {fmt}, {channels} ch, {bits} bit")
        pos += 8 + size + (size & 1)  # chunks are word-aligned
    return None


async def read_wav(chunks: AsyncIterator[bytes]) -> tuple[int, AsyncIterator[bytes]]:
    """Reads a streamed WAV's header; returns its sample rate and an iterator of its PCM."""
    buf = b""
    async for chunk in chunks:
        buf += chunk
        if (header := _wav_header(buf)) is not None:
            rate, start = header

            async def pcm():
                yield buf[start:]
                async for rest in chunks:
                    yield rest

            return rate, pcm()
        if len(buf) > WAV_HEADER_MAX:
            raise ValueError("no data chunk")
    raise ValueError("WAV ended before its data")


class PiperHttpTTS(TTSService):
    """POSTs {"text", "voice"} to {base_url}/synthesize and plays back the WAV it returns."""

    def __init__(self, *, base_url: str, voice: str | None, **kwargs):
        super().__init__(push_start_frame=True, push_stop_frames=True,
                         settings=TTSSettings(model=None, voice=voice, language=None), **kwargs)
        # The server root or the full /synthesize URL (configs written for Pipecat's service).
        root = base_url.rstrip("/").removesuffix("/synthesize")
        self._url = f"{root}/synthesize"
        self._session: aiohttp.ClientSession | None = None

    async def start(self, frame: StartFrame):
        await super().start(frame)
        self._session = aiohttp.ClientSession()

    async def stop(self, frame: EndFrame):
        await super().stop(frame)
        await self._close()

    async def cancel(self, frame: CancelFrame):
        await super().cancel(frame)
        await self._close()

    async def _close(self):
        if self._session:
            await self._session.close()
            self._session = None

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame, None]:
        # A failed utterance is a non-fatal error: the service stays usable for the next one.
        error = None
        try:
            async with self._session.post(self._url, json={"text": text, "voice": self._settings.voice}) as r:
                if r.status != 200:
                    error = f"Piper HTTP {r.status}: {(await r.text())[:200]}"
                else:
                    try:
                        rate, pcm = await read_wav(r.content.iter_chunked(self.chunk_size))
                    except ValueError as e:
                        error = f"Piper audio unusable: {e}"
                    else:  # at the WAV's own rate (Piper voices: often 22.05 kHz), resampled for output
                        async for frame in self._stream_audio_frames_from_iterator(
                                pcm, in_sample_rate=rate, context_id=context_id):
                            yield frame
        except aiohttp.ClientError as e:
            error = f"Piper HTTP request failed: {type(e).__name__}"
        if error:
            yield ErrorFrame(error=error)
            yield TTSStoppedFrame(context_id=context_id)
