"""Mock Android VoIP client for E2E tests emulating OkHttp WebSocket & audio streaming."""
import asyncio
import json
import logging
from typing import Any, Dict, List, Optional
import websockets
from websockets.client import WebSocketClientProtocol

logger = logging.getLogger(__name__)


class MockAndroidClient:
    """Emulates native Android app's OkHttp WebSocket and VoIP audio streaming."""
    def __init__(self, ws_base_url: str):
        self.ws_base_url = ws_base_url.rstrip("/")
        self.ws: Optional[WebSocketClientProtocol] = None
        self.received_control_frames: List[Dict[str, Any]] = []
        self.received_audio_chunks: List[bytes] = []
        self._reader_task: Optional[asyncio.Task] = None
        self.is_connected = False
        self._frame_events: Dict[str, asyncio.Event] = {}

    async def connect(self, call_id: str, token: Optional[str] = "test_token") -> None:
        """Establishes WebSocket connection to /api/call/ws/{call_id}."""
        url = f"{self.ws_base_url}/api/call/ws/{call_id}"
        if token:
            url += f"?token={token}"

        self.ws = await websockets.connect(url)
        self.is_connected = True
        self._reader_task = asyncio.create_task(self._reader_loop())

    async def _reader_loop(self) -> None:
        """Continuously listens for incoming frames from the backend."""
        try:
            async for message in self.ws:
                if isinstance(message, bytes):
                    self.received_audio_chunks.append(message)
                else:
                    data = json.loads(message)
                    self.received_control_frames.append(data)
                    msg_type = data.get("type", "")
                    if msg_type in self._frame_events:
                        self._frame_events[msg_type].set()
        except websockets.exceptions.ConnectionClosed:
            self.is_connected = False
        except Exception as e:
            logger.error(f"Error in mock android client reader: {e}")
            self.is_connected = False

    async def send_call_start(
        self,
        call_id: str,
        client_version: str = "1.0.0",
        manual: bool = False
    ) -> None:
        """Sends call_start control frame."""
        frame = {
            "type": "call_start",
            "call_id": call_id,
            "client_version": client_version,
            "manual": manual,
            "timestamp": int(asyncio.get_event_loop().time() * 1000)
        }
        await self.ws.send(json.dumps(frame))

    async def send_audio_config(
        self,
        sample_rate: int = 16000,
        chunk_size: int = 1024
    ) -> None:
        """Sends audio_config frame."""
        frame = {
            "type": "audio_config",
            "encoding": "pcm_s16le",
            "sample_rate": sample_rate,
            "channels": 1,
            "chunk_size": chunk_size
        }
        await self.ws.send(json.dumps(frame))

    async def send_pcm_audio(self, pcm_bytes: bytes) -> None:
        """Sends raw binary 16kHz PCM audio chunk."""
        await self.ws.send(pcm_bytes)

    async def send_user_transcript(self, text: str, is_final: bool = True) -> None:
        """Sends speech-to-text transcript frame."""
        self.received_control_frames = [f for f in self.received_control_frames if f.get("type") != "transcription"]
        if "transcription" in self._frame_events:
            self._frame_events["transcription"].clear()
        frame = {
            "type": "transcription",
            "sender": "user",
            "text": text,
            "is_final": is_final,
            "timestamp": int(asyncio.get_event_loop().time() * 1000)
        }
        await self.ws.send(json.dumps(frame))

    async def wait_for_frame(self, frame_type: str, timeout: float = 5.0) -> Dict[str, Any]:
        """Waits for a specific control frame type (e.g. call_ready, transcription)."""
        # Check existing frames first
        for i, frame in enumerate(self.received_control_frames):
            if frame.get("type") == frame_type:
                return self.received_control_frames.pop(i)

        if frame_type not in self._frame_events:
            self._frame_events[frame_type] = asyncio.Event()
        else:
            self._frame_events[frame_type].clear()

        try:
            await asyncio.wait_for(self._frame_events[frame_type].wait(), timeout=timeout)
            for i, frame in enumerate(self.received_control_frames):
                if frame.get("type") == frame_type:
                    return self.received_control_frames.pop(i)
            raise TimeoutError(f"Frame {frame_type} not received after event trigger")
        except asyncio.TimeoutError:
            raise TimeoutError(f"Timed out waiting for frame '{frame_type}' ({timeout}s)")

    async def hang_up(self, reason: str = "user_hangup") -> None:
        """Sends call_end frame and gracefully closes WebSocket."""
        if self.ws and self.is_connected:
            frame = {"type": "call_end", "reason": reason, "error_message": None}
            try:
                await self.ws.send(json.dumps(frame))
            except Exception:
                pass
            await self.ws.close()
        self.is_connected = False
        if self._reader_task:
            self._reader_task.cancel()

    async def close(self) -> None:
        await self.hang_up(reason="client_close")
