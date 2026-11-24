"""Pipecat serializer for the app<->backend WebSocket protocol.

Binary frames are raw PCM16 mono (16 kHz in, 24 kHz out); text frames are JSON messages.
"""
import json

from loguru import logger
from pipecat.frames.frames import (
    AudioRawFrame,
    Frame,
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputTransportMessageFrame,
    OutputTransportMessageUrgentFrame,
)
from pipecat.serializers.base_serializer import FrameSerializer


class HACallSerializer(FrameSerializer):
    class InputParams(FrameSerializer.InputParams):
        audio_in_sample_rate: int = 16000
        audio_out_sample_rate: int = 24000

    def __init__(self, params: InputParams | None = None):
        super().__init__(params or HACallSerializer.InputParams())

    async def serialize(self, frame: Frame) -> str | bytes | None:
        if isinstance(frame, AudioRawFrame):
            return await self._resample_audio_out(frame) or None
        if isinstance(frame, InterruptionFrame):
            await self._reset_audio_out()
            return '{"type":"clear"}'
        if isinstance(frame, (OutputTransportMessageFrame, OutputTransportMessageUrgentFrame)):
            if self.should_ignore_frame(frame):
                return None
            return json.dumps(frame.message, separators=(",", ":"), ensure_ascii=False)
        return None

    async def deserialize(self, data: str | bytes) -> Frame | None:
        if isinstance(data, (bytes, bytearray)):
            audio = await self._resample_audio_in(bytes(data))
            if not audio:
                return None
            return InputAudioRawFrame(audio=audio, sample_rate=self._sample_rate, num_channels=1)
        try:
            msg = json.loads(data)
        except json.JSONDecodeError:
            logger.warning("Ignoring non-JSON text message")
            return None
        if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
            logger.warning("Ignoring message without string 'type'")
            return None
        return InputTransportMessageFrame(message=msg)


def message_frame(msg: dict) -> OutputTransportMessageUrgentFrame:
    return OutputTransportMessageUrgentFrame(message=msg)
