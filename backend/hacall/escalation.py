"""Escalation: ha_voice_call_request -> notification -> call, by level, quiet hours, dedupe, anti-spam."""
import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta
from typing import Literal

from hacall.bot import Deps
from hacall.calls import CallService
from hacall.push import alert_cancel_payload, alert_payload, missed_payload, result_payload
from hacall.requests import LEVEL_RANK, MAX_LINKS, CallRequest, parse_request
from hacall.tools import ALWAYS_CRITICAL, FORBIDDEN_DOMAINS

log = logging.getLogger(__name__)
EVENT = "ha_voice_call_request"
OPEN = ("notified", "waiting", "calling")
UNANSWERED = ("no_answer", "rejected", "failed")  # failed = never usable; dropped = Dario was on the line


@dataclass
class Timings:
    normal_delay: float  # seconds
    retry_delay: float
    min_interval: float

    @classmethod
    def from_settings(cls, s) -> "Timings":
        return cls(s.normal_call_delay_min * 60, s.retry_delay_min * 60, s.min_call_interval_min * 60)


def quiet_end(now: datetime, start: str, end: str) -> datetime | None:
    """End of the quiet window containing `now` (naive local time), or None if outside it."""
    s, e = (dtime.fromisoformat(x) for x in (start, end))
    t = now.time()
    inside = (s <= t < e) if s <= e else (t >= s or t < e)
    if not inside:
        return None
    out = datetime.combine(now.date(), e)
    return out + timedelta(days=1) if out <= now else out


def eligible_actions(req: CallRequest, settings) -> list:
    """Actions "Gestisci tu" may run without a call: auto_ok, and neither the service nor the entity
    may be critical or in a forbidden domain; service and entity domain must match."""
    blocked = {d.strip().lower() for d in settings.critical_domains} | ALWAYS_CRITICAL | FORBIDDEN_DOMAINS
    out = []
    for a in req.allowed_actions:
        sd = a.service.strip().lower().split(".")[0]
        eid = a.entity_id.strip().lower()
        if a.auto_ok and sd == eid.split(".")[0] and not {sd, eid} & blocked:
            out.append(a)
    return out


class Escalation:
    def __init__(self, deps: Deps, calls: CallService, timings: Timings,
                 now: Callable[[], datetime] = datetime.now):
        self.deps, self.calls, self.t, self._now = deps, calls, timings, now
        self._reqs: dict[str, CallRequest] = {}  # open requests, mirrored to the store
        self._timers: dict[str, asyncio.Task] = {}
        self._due: set[str] = set()  # past their call time
        self._forced: set[str] = set()  # Dario asked for the call: skip quiet hours and anti-spam
        self._retried: set[str] = set()  # shortcut: not persisted, a restart may allow one extra retry
        self._last_call: float | None = None  # last non-urgent call start, for anti-spam
        self._lock = asyncio.Lock()
        self._bg: set[asyncio.Task] = set()

    def _ts(self) -> float:
        return time.time()  # wall clock; naive local now() is only for the quiet-hours window

    # lifecycle
    async def start(self) -> None:
        for r in await self.deps.store.open_requests():
            if r.status == "calling":  # the add-on stopped mid-call: never call twice
                await self._close(r, "missed", "Chiamata persa (riavvio)", missed=True)
                continue
            self._reqs[r.id] = r
            if r.level == "urgente":
                self._due.add(r.id)
            else:
                self._schedule(r.id, (r.notified_at or r.created_at) + self.t.normal_delay - self._ts())
        self.calls.on_call_end = self._on_call_end
        self.deps.ha.add_event_listener(EVENT, self.submit)
        self.deps.ha.add_state_listener(self._on_state)
        await self._dispatch()

    def close(self) -> None:
        for t in [*self._timers.values(), *self._bg]:
            t.cancel()
        self._timers.clear()

    # entry points
    async def submit(self, data: dict, context_id: str | None) -> CallRequest | None:
        try:
            r = parse_request(data, self.deps.ha.automation_for_context(context_id), self._ts())
        except ValueError as e:
            log.warning("invalid %s ignored: %s", EVENT, e)
            return None
        store = self.deps.store
        async with self._lock:
            if await store.is_suppressed(r.dedupe_key):
                r.status = "suppressed"
                await store.add_request(r)
                return r
            old = next((o for o in self._reqs.values() if o.dedupe_key == r.dedupe_key), None)
            if old:
                upgrade = LEVEL_RANK[r.level] > LEVEL_RANK[old.level]
                await self._save(old, context=r.context, links=r.links, level=r.level if upgrade else old.level)
                if upgrade:
                    await self._push(alert_payload(old, bool(eligible_actions(old, self.deps.settings))))
                    if old.level == "urgente" and old.status != "calling":
                        self._cancel(old.id)
                        self._due.add(old.id)
                r = old
            elif self._resolved(r):
                r.status = "resolved"
                await store.add_request(r)
                return r
            else:
                r.status, r.notified_at = ("info_sent" if r.level == "info" else "notified"), self._ts()
                await store.add_request(r)
                await self._push(alert_payload(r, bool(eligible_actions(r, self.deps.settings))))
                if r.level == "info":
                    return r
                self._reqs[r.id] = r
                if r.level == "urgente":
                    self._due.add(r.id)
                else:
                    self._schedule(r.id, self.t.normal_delay)
        await self._dispatch()
        return self._reqs.get(r.id, r)

    def open_keys(self) -> set[str]:
        return {r.dedupe_key for r in self._reqs.values()}

    async def resolve_key(self, dedupe_key: str) -> bool:
        """Close the open request with this key as resolved (alert cancelled); never one mid-call."""
        async with self._lock:
            r = next((r for r in self._reqs.values() if r.dedupe_key == dedupe_key), None)
            if r is None or r.status == "calling":
                return False
            await self._close(r, "resolved", "Risolta da sola")
            return True

    async def respond(self, request_id: str, action: Literal["call", "ignore", "handle", "suppress"]) -> CallRequest:
        r = self._reqs.get(request_id) or await self.deps.store.get_request(request_id)
        if r is None:
            raise KeyError(request_id)
        store = self.deps.store
        if action == "suppress":
            async with self._lock:
                # reversible: re-enabling the automation in HA restores the calls; a suppression row
                # only when no automation is known (or turning it off failed)
                if not (r.automation_id and await self._ha_call("automation.turn_off", r.automation_id, {})):
                    await store.add_suppression(r.dedupe_key)
                if r.id in self._reqs:
                    await self._close(r, "suppressed", "Non segnalare più")
            return r
        if action == "call" and r.id not in self._reqs:  # "Richiama" on missed, "Chiamami" on info
            async with self._lock:
                if r.id not in self._reqs:
                    r = await store.get_request(r.id)
                    if r.status not in ("missed", "info_sent"):
                        raise ValueError("not_open")
                    self._reqs[r.id] = r
                    await self._save(r, status="notified")
                r = self._reqs[r.id]
        if r.id not in self._reqs and not (action == "handle" and r.status == "info_sent"):
            raise ValueError("not_open")
        if action == "handle":
            async with self._lock:
                if r.id not in self._reqs:  # info requests are never open: re-check the stored status
                    r = await store.get_request(r.id)
                    if r.status != "info_sent":
                        raise ValueError("not_open")
                done, failed = [], []
                for a in eligible_actions(r, self.deps.settings):
                    (done if await self._ha_call(a.service, a.entity_id, a.data) else failed).append(a.service)
                text = "; ".join(filter(None, [f"Eseguito: {', '.join(done)}" if done else "",
                                               f"Non riuscito: {', '.join(failed)}" if failed else ""]))
                text = text or "Nessuna azione eseguibile"
                await self._close(r, "auto_handled", text, silent=True)
                await self._push(result_payload(r, text))
            return r
        if action == "ignore":
            async with self._lock:
                if r.id not in self._reqs:  # closed meanwhile (resolved, handled...)
                    raise ValueError("not_open")
                await self._close(r, "ignored", "Ignorata")
            return r
        if r.status != "calling":
            self._cancel(r.id)
            self._due.add(r.id)
            self._forced.add(r.id)
            await self._dispatch()
        return r

    # HA / call callbacks
    def _on_state(self, entity_id: str) -> None:
        # every state event re-checks all open requests: also catches changes missed while HA was down
        if any(r.status != "calling" and self._resolved(r) for r in self._reqs.values()):
            self._spawn(self._dispatch())

    async def _on_call_end(self, call_id: str, status: str, request_ids: list[str]) -> None:
        async with self._lock:
            for rid in request_ids:
                r = self._reqs.get(rid)
                if r is None or r.status != "calling":
                    continue
                if status not in UNANSWERED:
                    await self._close(r, "handled", "Gestita in chiamata")
                elif rid in self._retried:
                    await self._close(r, "missed", "Chiamata persa", missed=True)
                else:
                    self._retried.add(rid)
                    await self._save(r, status="notified")
                    self._schedule(rid, self.t.retry_delay)
        await self._dispatch()

    # core
    async def _dispatch(self) -> None:
        async with self._lock:
            for r in [r for r in self._reqs.values() if r.status != "calling" and self._resolved(r)]:
                await self._close(r, "resolved", "Risolta da sola")
            pending = [r for r in self._reqs.values() if r.status != "calling"]
            if active := self.calls._active:
                for r in pending:
                    try:
                        merged = await self.calls.add_to_call(active, r)
                    except ValueError as e:
                        log.warning("request %s not merged: %s", r.id, e)
                        merged = False
                    if merged:  # ringing or active: follows the call's outcome, notification kept until then
                        self._cancel(r.id)
                        self._due.discard(r.id)
                        await self._save(r, status="calling", call_id=active)
                    elif r.id in self._due:
                        await self._hold(r)
                return
            due = [r for r in pending if r.id in self._due]
            if not due:
                return
            urgent = any(r.level == "urgente" or r.id in self._forced for r in due)
            if not urgent:
                now, wait = self._now(), None
                if end := quiet_end(now, self.deps.settings.quiet_hours_start, self.deps.settings.quiet_hours_end):
                    wait = (end - now).total_seconds()
                elif self._last_call is not None and not all(r.id in self._retried for r in due):
                    wait = self._last_call + self.t.min_interval - self._ts()
                if wait is not None and wait > 0:
                    for r in due:
                        await self._save(r, status="waiting")
                        self._schedule(r.id, wait)
                    return
            batch = due + ([r for r in pending if r not in due and r.level == "normale"] if urgent else [])
            await self._call(batch, urgent)

    async def _call(self, batch: list[CallRequest], urgent: bool) -> None:
        entities, actions, links = [], [], []
        for r in batch:
            entities += [e for e in r.entities if e not in entities]
            actions += [a for a in r.allowed_actions if a not in actions]
            links += [l for l in r.links if l not in links]
        title = batch[0].title if len(batch) == 1 else f"{len(batch)} segnalazioni"
        context = "\n".join(f"- {r.title}: {r.context}" for r in batch)
        vp = next((r.voice_profile for r in batch if r.voice_profile), None)
        args = dict(title=title, context=context, entities=entities, allowed_actions=actions, persona_id=None,
                    level="urgente" if urgent else "normale", request_ids=[r.id for r in batch],
                    links=links[:MAX_LINKS])
        try:
            try:
                call_id = await self.calls.start_call(voice_profile=vp, **args)
            except ValueError:  # unknown_voice_profile: still call, with the default voice
                log.warning("unknown voice_profile %r, using the default", vp)
                call_id = await self.calls.start_call(voice_profile=None, **args)
        except RuntimeError as e:
            if str(e) == "busy":  # the slot was taken meanwhile: wait for its end
                for r in batch:
                    await self._hold(r)
                return
            log.error("escalation call not possible: %s", e)
            for r in batch:
                await self._close(r, "missed", f"Chiamata non riuscita ({e})", missed=True)
            return
        if not urgent:
            self._last_call = self._ts()
        for r in batch:
            self._cancel(r.id)
            self._due.discard(r.id)
            await self._save(r, status="calling", call_id=call_id)

    # helpers
    def _resolved(self, r: CallRequest) -> bool:
        get = self.deps.ha.get_state
        return bool(r.resolved_when) and all((get(c.entity_id) or {}).get("state") == c.state
                                             for c in r.resolved_when)

    async def _save(self, r: CallRequest, **fields) -> None:
        for k, v in fields.items():
            setattr(r, k, v)
        await self.deps.store.update_request(r.id, **fields)

    async def _ha_call(self, service: str, entity_id: str, data: dict) -> bool:
        domain, _, name = service.partition(".")
        try:
            await self.deps.ha.call_service(domain, name, {**data, "entity_id": entity_id})
            return True
        except Exception:
            log.exception("service %s on %s failed", service, entity_id)
            return False

    async def _close(self, r: CallRequest, status: str, outcome: str, missed: bool = False,
                     silent: bool = False, **fields) -> None:
        self._cancel(r.id)
        for s in (self._due, self._forced, self._retried):
            s.discard(r.id)
        self._reqs.pop(r.id, None)
        await self._save(r, status=status, outcome=outcome, **fields)
        if not silent:  # silent: a result push follows and replaces the alert
            await self._push(missed_payload(r) if missed else alert_cancel_payload(r.id))

    async def _push(self, payload: dict[str, str]) -> None:
        pusher, store = self.deps.pusher, self.deps.store
        tokens = await store.fcm_tokens() if pusher else []
        if not tokens:
            return
        try:
            for bad in await pusher.send_data(tokens, payload):
                await store.drop_fcm_token(bad)
        except Exception:
            log.exception("push %s failed", payload.get("type"))

    async def _hold(self, r: CallRequest) -> None:
        """Due but the slot is taken: on_call_end re-dispatches; the timer covers a call that never ends
        (e.g. a start_call in flight that fails)."""
        await self._save(r, status="waiting")
        self._schedule(r.id, self.t.retry_delay)

    def _schedule(self, rid: str, delay: float) -> None:
        self._cancel(rid)
        self._timers[rid] = asyncio.create_task(self._timer(rid, max(0.0, delay)))

    def _cancel(self, rid: str) -> None:
        if t := self._timers.pop(rid, None):
            t.cancel()

    async def _timer(self, rid: str, delay: float) -> None:
        await asyncio.sleep(delay)
        self._timers.pop(rid, None)  # never cancelled by the dispatch it triggers
        if rid in self._reqs:
            self._due.add(rid)
            try:
                await self._dispatch()
            except Exception:
                log.exception("escalation dispatch failed")

    def _spawn(self, coro) -> None:
        async def guard():
            try:
                await coro
            except Exception:
                log.exception("escalation dispatch failed")
        t = asyncio.create_task(guard())
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)
