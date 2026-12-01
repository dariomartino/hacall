import asyncio
import json
import logging
import os
from typing import Protocol

import firebase_admin
from firebase_admin import credentials, messaging

log = logging.getLogger(__name__)
APP_NAME = "hacall"
CALL_TTL = 60  # seconds: a stale ring is useless
ALERT_TTL = 86400  # alerts/results still matter after a day offline


class Pusher(Protocol):
    async def send_incoming_call(self, tokens: list[str], payload: dict[str, str]) -> list[str]:
        """Send to each token; return tokens that are no longer valid."""
        ...

    async def send_data(self, tokens: list[str], payload: dict[str, str], ttl: int = ALERT_TTL) -> list[str]:
        """Generic high-priority data message; return tokens that are no longer valid."""
        ...


def _links(links) -> dict[str, str]:
    """Optional `links` field: JSON list of {title, uri}, omitted when empty."""
    return {"links": json.dumps([{"title": l.title, "uri": l.uri} for l in links])} if links else {}


def incoming_call_payload(call_id, call_token, title, persona_id, level, now_ms, links=()) -> dict[str, str]:
    return {
        "type": "incoming_call",
        "call_id": str(call_id),
        "call_token": str(call_token),
        "title": str(title),
        "persona_id": str(persona_id),
        "level": str(level),
        "ts": str(now_ms),
        **_links(links),
    }


def alert_payload(req, can_handle: bool) -> dict[str, str]:
    return {"type": "alert", "request_id": req.id, "title": req.title, "context": req.context[:500],
            "level": req.level, "can_handle": "1" if can_handle else "0", **_links(req.links)}


def alert_cancel_payload(request_id) -> dict[str, str]:
    return {"type": "alert_cancel", "request_id": str(request_id)}


def missed_payload(req) -> dict[str, str]:
    return {"type": "missed", "request_id": req.id, "title": req.title}


def result_payload(req, text) -> dict[str, str]:
    return {"type": "result", "request_id": req.id, "title": req.title, "text": str(text)}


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
        return await self.send_data(tokens, payload, ttl=CALL_TTL)

    async def send_data(self, tokens: list[str], payload: dict[str, str], ttl: int = ALERT_TTL) -> list[str]:
        invalid: list[str] = []
        for token in tokens:
            msg = messaging.Message(
                data=payload,
                token=token,
                android=messaging.AndroidConfig(priority="high", ttl=ttl),
            )
            try:
                await asyncio.to_thread(messaging.send, msg, app=self._app)
            except (messaging.UnregisteredError, messaging.SenderIdMismatchError):
                invalid.append(token)
            except Exception as e:
                log.warning("FCM send failed for token ...%s: %s", token[-6:], type(e).__name__)
        return invalid
