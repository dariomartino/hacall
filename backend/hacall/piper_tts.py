"""TTS through Piper's own HTTP server (`python -m piper.http_server`).

Pipecat's PiperHttpTTSService imports the local `piper` package (GPL-3.0, ~34 MB) at module
load even though it only talks HTTP; this is the same request without that dependency.
"""
from collections.abc import AsyncGenerator

import aiohttp
from pipecat.frames.frames import CancelFrame, EndFrame, ErrorFrame, Frame, StartFrame, TTSStoppedFrame
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService


class PiperHttpTTS(TTSService):
    """POSTs {"text", "voice"} to {base_url}/synthesize and plays back the WAV it returns."""

    def __init__(self, *, base_url: str, voice: str | None, **kwargs):
        super().__init__(push_start_frame=True, push_stop_frames=True,
                         settings=TTSSettings(model=None, voice=voice, language=None), **kwargs)
        self._url = f"{base_url.rstrip('/')}/synthesize"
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
        try:
            async with self._session.post(self._url, json={"text": text, "voice": self._settings.voice}) as r:
                if r.status != 200:
                    yield ErrorFrame(error=f"Piper HTTP {r.status}: {(await r.text())[:200]}")
                    yield TTSStoppedFrame(context_id=context_id)
                    return
                # Frames carry the WAV header's rate (Piper voices are usually 22.05 kHz).
                async for frame in self._stream_audio_frames_from_iterator(
                        r.content.iter_chunked(self.chunk_size), strip_wav_header=True, context_id=context_id):
                    yield frame
        except aiohttp.ClientError as e:
            yield ErrorFrame(error=f"Piper HTTP request failed: {type(e).__name__}")
            yield TTSStoppedFrame(context_id=context_id)
