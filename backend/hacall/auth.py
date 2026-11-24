import hashlib
import hmac
import secrets
import time
from collections import deque
from collections.abc import Callable

from .settings import Settings
from .store import CallRecord, Device, Store

PAIR_WINDOW_S = 600
PAIR_MAX_FAILURES = 5
# shortcut: global in-memory limiter (single home, resets on restart); per-IP if exposed more widely
_failures: deque[float] = deque()


def hash_secret(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


async def pair(store: Store, settings: Settings, code: str, device_name: str,
               now: Callable[[], float] = time.monotonic) -> str:
    t = now()
    while _failures and t - _failures[0] >= PAIR_WINDOW_S:
        _failures.popleft()
    if len(_failures) >= PAIR_MAX_FAILURES:
        raise PermissionError("too_many_attempts")
    if not hmac.compare_digest(code.encode(), settings.pairing_code.encode()):
        _failures.append(t)
        raise PermissionError("invalid_code")
    key = secrets.token_urlsafe(32)
    await store.add_device(device_name, hash_secret(key))
    return key


async def device_from_header(store: Store, authorization: str | None) -> Device:
    scheme, _, key = (authorization or "").partition(" ")
    device = await store.get_device_by_key_hash(hash_secret(key)) if scheme == "Bearer" and key else None
    if device is None:
        raise PermissionError("unauthorized")
    return device


def new_call_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, hash_secret(token)


async def consume_call_token(store: Store, call_id: str, token: str, now: float) -> CallRecord:
    call = await store.get_call(call_id)
    if (call is None or call.token_used or now > call.token_expires_at
            or not hmac.compare_digest(call.call_token_hash, hash_secret(token))):
        raise PermissionError("invalid_call_token")
    await store.update_call(call_id, token_used=True)
    call.token_used = True
    return call
