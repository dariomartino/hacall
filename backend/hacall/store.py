import json
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Literal

import aiosqlite

from hacall.requests import CallRequest, Condition, Link
from hacall.tools import AllowedAction

SCHEMA_VERSION = 3
SCHEMA = """
CREATE TABLE devices (id INTEGER PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
  fcm_token TEXT UNIQUE);
CREATE TABLE personas (id TEXT PRIMARY KEY, device_id INTEGER NOT NULL, name TEXT NOT NULL,
  ai_name TEXT NOT NULL, tone TEXT NOT NULL, voice_profile TEXT, is_default INTEGER NOT NULL);
CREATE TABLE calls (call_id TEXT PRIMARY KEY, title TEXT, context TEXT, persona_id TEXT,
  voice_profile TEXT, status TEXT NOT NULL, call_token_hash TEXT, token_expires_at REAL,
  token_used INTEGER NOT NULL, created_at REAL NOT NULL, answered_at REAL, ended_at REAL,
  end_reason TEXT);
CREATE TABLE transcript (id INTEGER PRIMARY KEY, call_id TEXT NOT NULL, role TEXT NOT NULL,
  text TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE actions (id INTEGER PRIMARY KEY, call_id TEXT NOT NULL, service TEXT NOT NULL,
  entity_id TEXT, status TEXT NOT NULL, message TEXT, ts REAL NOT NULL);
"""
SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, title TEXT NOT NULL, context TEXT NOT NULL,
  level TEXT NOT NULL, dedupe_key TEXT NOT NULL, created_at REAL NOT NULL, entities TEXT NOT NULL,
  allowed_actions TEXT NOT NULL, resolved_when TEXT NOT NULL, voice_profile TEXT, automation_id TEXT,
  status TEXT NOT NULL, notified_at REAL, call_id TEXT, outcome TEXT);
CREATE TABLE IF NOT EXISTS suppressions (dedupe_key TEXT PRIMARY KEY, created_at REAL NOT NULL);
"""
SCHEMA_V3 = "ALTER TABLE requests ADD COLUMN links TEXT NOT NULL DEFAULT '[]';"


@dataclass
class Device:
    id: int
    name: str
    key_hash: str
    fcm_token: str | None


@dataclass
class Persona:
    id: str
    name: str
    ai_name: str
    tone: Literal["informale", "formale"]
    voice_profile: str | None
    is_default: bool


@dataclass
class CallRecord:
    call_id: str
    title: str
    context: str
    persona_id: str | None
    voice_profile: str | None
    status: Literal["ringing", "active", "completed", "no_answer", "rejected", "dropped", "failed"]
    call_token_hash: str
    token_expires_at: float
    token_used: bool
    created_at: float
    answered_at: float | None
    ended_at: float | None
    end_reason: str | None


@dataclass
class TranscriptLine:
    role: str
    text: str
    ts: float


@dataclass
class ActionLine:
    service: str
    entity_id: str
    status: str
    message: str
    ts: float


_CALL_FIELDS = [f.name for f in fields(CallRecord)]
_UPDATABLE = set(_CALL_FIELDS) - {"call_id"}
_REQ_FIELDS = [f.name for f in fields(CallRequest)]
_REQ_JSON = {"entities", "allowed_actions", "resolved_when", "links"}
_REQ_UPDATABLE = set(_REQ_FIELDS) - {"id"}


def _req_json(k, v):
    return json.dumps([asdict(x) if hasattr(x, "__dataclass_fields__") else x for x in v]) if k in _REQ_JSON else v


def _request(r) -> CallRequest:
    d = {k: json.loads(v) if k in _REQ_JSON else v for k, v in dict(r).items()}
    d["allowed_actions"] = [AllowedAction(**a) for a in d["allowed_actions"]]
    d["resolved_when"] = [Condition(**c) for c in d["resolved_when"]]
    d["links"] = [Link(**l) for l in d["links"]]
    return CallRequest(**d)


def _call(r) -> CallRecord:
    return CallRecord(**{**dict(r), "token_used": bool(r["token_used"])})


class Store:
    def __init__(self, db: aiosqlite.Connection):
        self._db = db
        db.row_factory = aiosqlite.Row

    @classmethod
    async def open(cls, path: Path) -> "Store":
        db = await aiosqlite.connect(path)
        self = cls(db)
        version = (await (await db.execute("PRAGMA user_version")).fetchone())[0]
        if version < SCHEMA_VERSION:
            steps = (SCHEMA, SCHEMA_V2, SCHEMA_V3)[version:]
            # one transaction: a crash mid-migration must not leave new columns with the old version
            await db.executescript("BEGIN;" + "".join(steps) + f"PRAGMA user_version = {SCHEMA_VERSION}; COMMIT;")
        await db.commit()
        return self

    async def close(self):
        await self._db.close()

    async def _one(self, sql, *args):
        return await (await self._db.execute(sql, args)).fetchone()

    async def _all(self, sql, *args):
        return await (await self._db.execute(sql, args)).fetchall()

    async def _run(self, sql, *args):
        cur = await self._db.execute(sql, args)
        await self._db.commit()
        return cur

    # devices
    async def add_device(self, name: str, key_hash: str) -> int:
        return (await self._run("INSERT INTO devices (name, key_hash) VALUES (?, ?)", name, key_hash)).lastrowid

    async def get_device_by_key_hash(self, key_hash: str) -> Device | None:
        r = await self._one("SELECT * FROM devices WHERE key_hash = ?", key_hash)
        return Device(**dict(r)) if r else None

    async def set_fcm_token(self, device_id: int, token: str):
        await self._db.execute("UPDATE devices SET fcm_token = NULL WHERE fcm_token = ?", (token,))
        await self._db.execute("UPDATE devices SET fcm_token = ? WHERE id = ?", (token, device_id))
        await self._db.commit()

    async def fcm_tokens(self) -> list[str]:
        return [r[0] for r in await self._all("SELECT fcm_token FROM devices WHERE fcm_token IS NOT NULL ORDER BY id")]

    async def drop_fcm_token(self, token: str):
        await self._run("UPDATE devices SET fcm_token = NULL WHERE fcm_token = ?", token)

    # personas
    async def replace_personas(self, device_id: int, personas: list[Persona]):
        if sum(p.is_default for p in personas) > 1:
            raise ValueError("more than one default persona")
        try:
            # Single home: a re-paired device takes over persona ids an old device still owns.
            ids = [p.id for p in personas]
            await self._db.execute(
                f"DELETE FROM personas WHERE device_id = ? OR id IN ({', '.join('?' * len(ids))})",
                (device_id, *ids))
            await self._db.executemany(
                "INSERT INTO personas VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(p.id, device_id, p.name, p.ai_name, p.tone, p.voice_profile, int(p.is_default)) for p in personas],
            )
            await self._db.commit()
        except BaseException:
            await self._db.rollback()
            raise

    @staticmethod
    def _persona(r) -> Persona | None:
        if not r:
            return None
        d = dict(r)
        d.pop("device_id")
        return Persona(**{**d, "is_default": bool(d["is_default"])})

    async def get_persona(self, persona_id: str) -> Persona | None:
        return self._persona(await self._one("SELECT * FROM personas WHERE id = ?", persona_id))

    async def default_persona(self) -> Persona | None:
        return self._persona(await self._one("SELECT * FROM personas WHERE is_default = 1 LIMIT 1"))

    # calls
    async def create_call(self, call: CallRecord):
        cols = ", ".join(_CALL_FIELDS)
        marks = ", ".join("?" * len(_CALL_FIELDS))
        await self._run(f"INSERT INTO calls ({cols}) VALUES ({marks})", *asdict(call).values())

    async def update_call(self, call_id: str, **f):
        if bad := set(f) - _UPDATABLE:
            raise ValueError(f"unknown call fields: {sorted(bad)}")
        if f:  # keys are whitelisted above
            sets = ", ".join(f"{k} = ?" for k in f)
            await self._run(f"UPDATE calls SET {sets} WHERE call_id = ?", *f.values(), call_id)

    async def mark_token_used(self, call_id: str, token_hash: str, now: float) -> bool:
        # atomic single-use: SQL match on a 256-bit hash, one row changes at most once
        cur = await self._run(
            "UPDATE calls SET token_used = 1 WHERE call_id = ? AND call_token_hash = ? "
            "AND token_used = 0 AND token_expires_at >= ?", call_id, token_hash, now)
        return cur.rowcount == 1

    async def get_call(self, call_id: str) -> CallRecord | None:
        r = await self._one("SELECT * FROM calls WHERE call_id = ?", call_id)
        return _call(r) if r else None

    async def calls_with_status(self, *statuses: str) -> list[CallRecord]:
        marks = ", ".join("?" * len(statuses))
        return [_call(r) for r in await self._all(f"SELECT * FROM calls WHERE status IN ({marks})", *statuses)]

    async def list_calls(self, limit: int, offset: int) -> list[CallRecord]:
        rows = await self._all("SELECT * FROM calls ORDER BY created_at DESC LIMIT ? OFFSET ?", limit, offset)
        return [_call(r) for r in rows]

    # transcript / actions
    async def add_transcript(self, call_id: str, role: str, text: str):
        await self._run("INSERT INTO transcript (call_id, role, text, ts) VALUES (?, ?, ?, ?)",
                        call_id, role, text, time.time())

    async def transcript(self, call_id: str) -> list[TranscriptLine]:
        rows = await self._all("SELECT role, text, ts FROM transcript WHERE call_id = ? ORDER BY id", call_id)
        return [TranscriptLine(**dict(r)) for r in rows]

    async def add_action(self, call_id: str, service: str, entity_id: str, status: str, message: str):
        await self._run("INSERT INTO actions (call_id, service, entity_id, status, message, ts) VALUES (?, ?, ?, ?, ?, ?)",
                        call_id, service, entity_id, status, message, time.time())

    async def actions(self, call_id: str) -> list[ActionLine]:
        rows = await self._all(
            "SELECT service, entity_id, status, message, ts FROM actions WHERE call_id = ? ORDER BY id", call_id)
        return [ActionLine(**dict(r)) for r in rows]

    # requests
    async def add_request(self, r: CallRequest):
        vals = [_req_json(k, getattr(r, k)) for k in _REQ_FIELDS]
        await self._run(f"INSERT INTO requests ({', '.join(_REQ_FIELDS)}) VALUES ({', '.join('?' * len(vals))})", *vals)

    async def update_request(self, id: str, **f):
        if bad := set(f) - _REQ_UPDATABLE:
            raise ValueError(f"unknown request fields: {sorted(bad)}")
        if f:  # keys are whitelisted above
            sets = ", ".join(f"{k} = ?" for k in f)
            await self._run(f"UPDATE requests SET {sets} WHERE id = ?", *[_req_json(k, v) for k, v in f.items()], id)

    async def get_request(self, id: str) -> CallRequest | None:
        r = await self._one("SELECT * FROM requests WHERE id = ?", id)
        return _request(r) if r else None

    async def open_requests(self) -> list[CallRequest]:
        rows = await self._all("SELECT * FROM requests WHERE status IN ('notified', 'waiting', 'calling') "
                               "ORDER BY created_at")
        return [_request(r) for r in rows]

    async def list_requests(self, limit: int, offset: int) -> list[CallRequest]:
        rows = await self._all("SELECT * FROM requests ORDER BY created_at DESC LIMIT ? OFFSET ?", limit, offset)
        return [_request(r) for r in rows]

    async def add_suppression(self, key: str):
        await self._run("INSERT OR IGNORE INTO suppressions (dedupe_key, created_at) VALUES (?, ?)", key, time.time())

    async def is_suppressed(self, key: str) -> bool:
        return await self._one("SELECT 1 FROM suppressions WHERE dedupe_key = ?", key) is not None

    async def count_requests(self, dedupe_prefix: str, level: str, since: float) -> int:
        r = await self._one("SELECT COUNT(*) FROM requests WHERE substr(dedupe_key, 1, ?) = ? AND level = ? "
                            "AND created_at >= ? AND status != 'suppressed'",
                            len(dedupe_prefix), dedupe_prefix, level, since)
        return r[0]

    async def recent_requests(self, dedupe_prefix: str, status: str, limit: int) -> list[CallRequest]:
        rows = await self._all("SELECT * FROM requests WHERE substr(dedupe_key, 1, ?) = ? AND status = ? "
                               "ORDER BY created_at DESC LIMIT ?", len(dedupe_prefix), dedupe_prefix, status, limit)
        return [_request(r) for r in rows]

    async def unresolved_requests(self, dedupe_prefix: str, since: float) -> list[CallRequest]:
        """Requests with the prefix still open, or created since `since` and not resolved, oldest first."""
        rows = await self._all("SELECT * FROM requests WHERE substr(dedupe_key, 1, ?) = ? AND (status IN "
                               "('notified', 'waiting', 'calling') OR (created_at >= ? AND status != 'resolved')) "
                               "ORDER BY created_at", len(dedupe_prefix), dedupe_prefix, since)
        return [_request(r) for r in rows]
