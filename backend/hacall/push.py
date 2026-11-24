import asyncio
import logging
import os
from typing import Protocol

import firebase_admin
from firebase_admin import credentials, messaging

log = logging.getLogger(__name__)
APP_NAME = "hacall"


class Pusher(Protocol):
    async def send_incoming_call(self, tokens: list[str], payload: dict[str, str]) -> list[str]:
        """Send to each token; return tokens that are no longer valid."""
        ...


def incoming_call_payload(call_id, call_token, title, persona_id, level, now_ms) -> dict[str, str]:
    return {
        "type": "incoming_call",
        "call_id": str(call_id),
        "call_token": str(call_token),
        "title": str(title),
        "persona_id": str(persona_id),
        "level": str(level),
        "ts": str(now_ms),
    }


class FirebasePusher:
    def __init__(self, credentials_path: str):
        if not os.path.isfile(credentials_path):
            raise FileNotFoundError(f"Firebase credentials file not found: {credentials_path}")
        cred = credentials.Certificate(credentials_path)
        try:
            self._app = firebase_admin.initialize_app(cred, name=APP_NAME)
        except ValueError:  # already initialized in this process
            self._app = firebase_admin.get_app(APP_NAME)

    async def send_incoming_call(self, tokens: list[str], payload: dict[str, str]) -> list[str]:
        invalid: list[str] = []
        for token in tokens:
            msg = messaging.Message(
                data=payload,
                token=token,
                android=messaging.AndroidConfig(priority="high", ttl=60),
            )
            try:
                await asyncio.to_thread(messaging.send, msg, app=self._app)
            except (messaging.UnregisteredError, messaging.SenderIdMismatchError):
                invalid.append(token)
            except Exception as e:
                log.warning("FCM send failed for token ...%s: %s", token[-6:], type(e).__name__)
        return invalid
