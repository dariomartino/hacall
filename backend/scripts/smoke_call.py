"""Manual smoke test: play a 16 kHz mono WAV into a call in real time, save the reply audio.

    uv run -p 3.12 python scripts/smoke_call.py --url ws://localhost:8000 \
        --call-id ID --token TOKEN --wav in.wav --out out.wav

Prints every JSON message with the seconds since connect. Stops on the server's hangup,
or on Ctrl+C (sends hangup "user").
"""
import argparse
import asyncio
import json
import time
import wave

import websockets

CHUNK_MS = 20


async def main(a):
    with wave.open(a.wav, "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise SystemExit("in.wav must be 16 kHz mono PCM16")
        pcm = w.readframes(w.getnframes())
    received = bytearray()
    t0 = time.monotonic()
    async with websockets.connect(f"{a.url}/ws/call/{a.call_id}?token={a.token}") as ws:
        async def send_audio():
            step = 16000 * 2 * CHUNK_MS // 1000
            for i in range(0, len(pcm), step):
                await ws.send(pcm[i:i + step])
                await asyncio.sleep(CHUNK_MS / 1000)
            print(f"{time.monotonic() - t0:7.2f}s  [wav finished]")

        sender = asyncio.create_task(send_audio())
        try:
            async for msg in ws:
                if isinstance(msg, bytes):
                    received.extend(msg)
                    continue
                print(f"{time.monotonic() - t0:7.2f}s  {msg}")
                if json.loads(msg).get("type") == "hangup":
                    break
        except (KeyboardInterrupt, asyncio.CancelledError):
            await ws.send(json.dumps({"type": "hangup", "reason": "user"}))
        finally:
            sender.cancel()
    with wave.open(a.out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(bytes(received))
    print(f"saved {len(received) / 48000:.1f}s of audio to {a.out}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("--url", "--call-id", "--token", "--wav", "--out"):
        p.add_argument(name, required=True)
    asyncio.run(main(p.parse_args()))
