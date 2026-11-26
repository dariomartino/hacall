"""In-house Piper HTTP TTS against a loopback fake Piper server (no network)."""
import io
import wave

from aiohttp import web
from aiohttp.test_utils import TestServer
from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame, TTSSpeakFrame
from pipecat.tests.utils import run_test

from hacall.piper_tts import PiperHttpTTS, read_wav

PCM = b"\x01\x02" * 2205  # 0.1 s at 22.05 kHz, Piper's usual voice rate


def wav(pcm: bytes, rate: int = 22050, channels: int = 1, width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def with_list_chunk(data: bytes) -> bytes:
    """The same WAV with an odd-sized LIST chunk (plus its pad byte) between fmt and data."""
    return data[:36] + b"LIST" + (5).to_bytes(4, "little") + b"INFO!" + b"\x00" + data[36:]


async def chunks(data: bytes, *sizes: int):
    for n in sizes:
        yield data[:n]
        data = data[n:]
    yield data


async def fake_piper(status=200, body=None):
    requests = []

    async def synthesize(request):
        requests.append(await request.json())
        if status != 200:
            return web.Response(status=status, text="voice not found")
        return web.Response(body=body or wav(PCM), content_type="audio/wav")

    app = web.Application()
    app.router.add_post("/synthesize", synthesize)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    return server, requests


async def test_piper_posts_text_and_voice_and_streams_wav_audio():
    server, requests = await fake_piper()
    try:
        tts = PiperHttpTTS(base_url=str(server.make_url("/")), voice="it_IT-paola-medium")
        down, _ = await run_test(tts, frames_to_send=[TTSSpeakFrame("Ciao Dario")])
    finally:
        await server.close()
    assert requests == [{"text": "Ciao Dario", "voice": "it_IT-paola-medium"}]
    audio = [f for f in down if isinstance(f, TTSAudioRawFrame)]
    assert audio and {f.sample_rate for f in audio} == {tts.sample_rate} == {24000}
    # Rate read from the WAV header (22.05 kHz), then resampled: 0.1 s at 24 kHz is 4800 bytes.
    # Misread as 24 kHz it would stay 4410 bytes.
    assert sum(len(f.audio) for f in audio) >= 4800


async def test_piper_error_status_is_a_nonfatal_error():
    server, _ = await fake_piper(status=500)
    try:
        tts = PiperHttpTTS(base_url=str(server.make_url("/")), voice="x")
        down, up = await run_test(tts, frames_to_send=[TTSSpeakFrame("Ciao")])
    finally:
        await server.close()
    errors = [f for f in up if isinstance(f, ErrorFrame)]
    # Match on our prefix: Pipecat's "TTS context <uuid4> ..." error can contain "500" by chance.
    assert [e.error for e in errors if e.error.startswith("Piper")] == ["Piper HTTP 500: voice not found"]
    assert not any(e.fatal for e in errors)  # the other one is Pipecat's "completed with no audio"
    assert tts.is_usable  # the next utterance is tried again
    assert not any(isinstance(f, TTSAudioRawFrame) for f in down)


async def test_wav_with_extra_chunk_and_split_header_gives_only_pcm():
    for data in (wav(PCM), with_list_chunk(wav(PCM))):
        rate, pcm = await read_wav(chunks(data, 10, 20))  # header split mid-way, twice
        assert rate == 22050
        assert b"".join([c async for c in pcm]) == PCM  # no header (or LIST) bytes


async def test_piper_rejects_audio_not_16bit_mono():
    for body in (wav(PCM, channels=2), wav(b"\x80" * 2205, width=1), b"not a wav at all"):
        server, _ = await fake_piper(body=body)
        try:
            tts = PiperHttpTTS(base_url=str(server.make_url("/")), voice="x")
            down, up = await run_test(tts, frames_to_send=[TTSSpeakFrame("Ciao")])
        finally:
            await server.close()
        errors = [f for f in up if isinstance(f, ErrorFrame) and "Piper audio" in f.error]
        assert len(errors) == 1 and not errors[0].fatal, body[:40]
        assert not any(isinstance(f, TTSAudioRawFrame) for f in down)


def test_piper_base_url_accepts_root_or_synthesize_url():
    for url in ("http://piper:5000", "http://piper:5000/", "http://piper:5000/synthesize",
                "http://piper:5000/synthesize/"):
        assert PiperHttpTTS(base_url=url, voice="v")._url == "http://piper:5000/synthesize"
