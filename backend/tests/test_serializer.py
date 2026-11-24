import json

from pipecat.frames.frames import (
    InputAudioRawFrame,
    InputTransportMessageFrame,
    InterruptionFrame,
    OutputAudioRawFrame,
    OutputTransportMessageFrame,
    TextFrame,
)
from pipecat.processors.frame_processor import FrameProcessorSetup

from hacall.serializer import HACallSerializer, message_frame


async def make():
    s = HACallSerializer()
    await s.setup(FrameProcessorSetup(audio_in_sample_rate=16000, audio_out_sample_rate=24000, clock=None, task_manager=None, pipeline_worker=None))
    return s


async def test_audio_out_is_24k_bytes():
    s = await make()
    # 20 ms @ 16 kHz mono int16 = 640 bytes; stream resampler may buffer, so judge the total
    frame = OutputAudioRawFrame(audio=b"\x01\x00" * 320, sample_rate=16000, num_channels=1)
    total = 0
    for _ in range(50):
        out = await s.serialize(frame)
        total += len(out or b"")
    assert abs(total - 50 * 960) <= 64


async def test_interruption_becomes_clear():
    s = await make()
    assert await s.serialize(InterruptionFrame()) == '{"type":"clear"}'


async def test_message_roundtrip():
    s = await make()
    msg = {"type": "transcript", "role": "user", "text": "è già così"}
    wire = await s.serialize(message_frame(msg))
    assert wire == json.dumps(msg, separators=(",", ":"), ensure_ascii=False)
    assert await s.serialize(OutputTransportMessageFrame(message=msg)) == wire
    frame = await s.deserialize(wire)
    assert isinstance(frame, InputTransportMessageFrame) and frame.message == msg
    assert await s.serialize(TextFrame("x")) is None


async def test_binary_in_becomes_input_audio():
    s = await make()
    frame = await s.deserialize(b"\x01\x00" * 320)
    assert isinstance(frame, InputAudioRawFrame)
    assert frame.sample_rate == 16000 and frame.num_channels == 1 and len(frame.audio) == 640


async def test_bad_json_ignored():
    s = await make()
    for bad in ("{nope", "[1,2]", "42", '{"x":1}', '{"type":3}'):
        assert await s.deserialize(bad) is None
