"""Sentinel engine: tracks state durations, runs the detectors periodically and on state changes,
dedupes, triages and submits candidates through Escalation."""
import asyncio
import logging
import time
from dataclasses import replace
from datetime import datetime
from typing import Protocol

from hacall import automations
from hacall.bot import Deps
from hacall.escalation import quiet_end
from hacall.requests import MAX_CONTEXT, MAX_TITLE
from hacall.sentinel.detectors import DETECTORS, LABELS, Candidate, SentinelConfig, Snapshot
from hacall.sentinel.registry import IGNORE_LABEL, label_ignored, load_registry, set_ignored

log = logging.getLogger(__name__)
REGISTRY_REFRESH = 30 * 60
PREFIX = "sentinel:"
MISSES_TO_CLOSE = 2
# quiet because the time window ended, not because the problem went away: only resolved_when closes them
NO_ENGINE_CLOSE = {"door_open_night"}
NEGATIVES = 10  # past ignored requests of the same detector shown to the triage
NEGATIVE_CHARS = 200  # keeps the triage prompt small
WEEK = 7 * 86400
BATTERY_REARM_MARGIN = 5  # percentage points above the threshold before low_battery can fire again
# state changes of these domains trigger an immediate evaluation (safety); timed detectors wait for the tick
KICK_DOMAINS = {"binary_sensor", "siren", "alarm_control_panel"}
KICK_DEBOUNCE = 1.0  # seconds: a burst of events is merged into one evaluation
NOT_THERE = {"unavailable", "unknown"}
SEED_WINDOW = 86400  # keys fired in the last day are not re-notified after an add-on restart


class Triage(Protocol):
    async def review(self, c: Candidate, states: dict, negatives: list[str],
                     automations: dict[str, list[str]] | None = None) -> Candidate | None: ...


def _ts(iso: str | None) -> float | None:
    try:
        return datetime.fromisoformat(iso).timestamp() if iso else None
    except ValueError:
        return None


class Sentinel:
    def __init__(self, deps: Deps, escalation, triage: Triage, cfg: SentinelConfig,
                 now=time.time, local_now=datetime.now, interval: float = 60.0):
        self.deps, self.esc, self.triage, self.cfg = deps, escalation, triage, cfg
        self._now, self._local_now, self._interval = now, local_now, interval
        self._registry = {}
        # ignore label set from the app -> re-applied after each refresh until HA's registry agrees:
        # a refresh in flight during the PUT would otherwise bring back the old labels
        self._overrides: dict[str, bool] = {}
        self._related: dict[str, list[str]] = {}  # entity -> automations referencing it, until the next refresh
        self._since: dict[str, float] = {}
        self._state: dict[str, str] = {}  # last seen state, to tell state changes from attribute-only ones
        # keys fired in the current occurrence -> consecutive periodic evaluations without the candidate;
        # a key fires once per occurrence and is re-armed only when its condition goes away
        self._active: dict[str, int] = {}
        self._ents: dict[str, set[str]] = {}  # entities of each active key, to tell "gone" from "HA not ready"
        self._rw: dict[str, list[tuple[str, str]]] = {}  # resolved_when of each active key
        # active keys whose resolved_when held since they fired: the occurrence is over, the next candidate is new
        self._rearm: set[str] = set()
        self._lock = asyncio.Lock()
        self._triage_lock = asyncio.Lock()  # one triage at a time: the weekly cap must see earlier submits
        self._kicked = False
        self._bg: set[asyncio.Task] = set()

    async def start(self) -> None:
        if not self.cfg.enabled:
            return
        self._sync()
        self._active = {k: 0 for k in self.esc.open_keys() if k.startswith(PREFIX)}  # adopt after a restart
        # also recent ignored/handled/info_sent ones: persistent conditions must not re-alert on every restart
        for r in await self.deps.store.unresolved_requests(PREFIX, self._now() - SEED_WINDOW):
            self._active[r.dedupe_key] = 0
            self._ents[r.dedupe_key] = {*r.entities, *(c.entity_id for c in r.resolved_when)}
            self._rw[r.dedupe_key] = [(c.entity_id, c.state) for c in r.resolved_when]
        self.deps.ha.add_state_listener(self._on_state)
        self.deps.ha.add_connect_listener(self._on_connect)
        self._spawn(self._every(self._interval, self.evaluate))
        self._spawn(self._every(REGISTRY_REFRESH, self._refresh))
        self._spawn(self._reload())  # in background: registry commands must not block the add-on startup

    def close(self) -> None:
        for t in self._bg:
            t.cancel()

    async def evaluate(self) -> None:
        if not self.cfg.enabled:
            return
        await self._run(count_misses=True)

    # HA callbacks
    def _on_state(self, entity_id: str) -> None:
        st = self.deps.ha.get_state(entity_id)
        if st is None:
            self._since.pop(entity_id, None)
            self._state.pop(entity_id, None)
        elif st.get("state") != self._state.get(entity_id):
            self._state[entity_id], self._since[entity_id] = st.get("state"), self._now()
        else:
            return  # attribute-only change: duration and detectors unaffected
        get = self.deps.ha.get_state
        for key, conds in self._rw.items():  # exact states only: unavailable/missing never re-arms
            if any(e == entity_id for e, _ in conds) and all((get(e) or {}).get("state") == v for e, v in conds):
                self._rearm.add(key)
        if entity_id.split(".", 1)[0] in KICK_DOMAINS and not self._kicked:
            self._kicked = True
            self._spawn(self._kick())

    def _on_connect(self) -> None:
        self._sync()  # changes missed while disconnected carry HA's last_changed
        self._spawn(self._reload())

    # internals
    async def _kick(self) -> None:
        await asyncio.sleep(KICK_DEBOUNCE)  # events meanwhile join this evaluation
        self._kicked = False
        # misses count on periodic runs only: a burst of events (e.g. during a reconnect, while the
        # state cache refills) must not close requests
        await self._run(count_misses=False)

    async def _reload(self) -> None:
        """Registry refresh, then an evaluation: don't wait a whole tick after start or a reconnect."""
        await self._refresh()
        await self._run(count_misses=False)

    async def _run(self, count_misses: bool) -> None:
        async with self._lock:
            pending = await self._evaluate(count_misses)
        # triage (LLM, up to triage.TIMEOUT each) runs outside the lock: it never delays a safety alarm
        async with self._triage_lock:
            for key, c, states in pending:
                await self._review(key, c, states)

    async def _review(self, key: str, c: Candidate, states: dict) -> None:
        try:
            c = await self._triage(c, states)
            if c is not None and key in self._active:  # not closed while triaging
                await self.esc.submit(self._data(c, key), None)
        except Exception:
            log.exception("sentinel candidate %s failed, retrying next run", key)
            self._forget(key)

    def _forget(self, key: str) -> None:
        self._active.pop(key, None)
        self._ents.pop(key, None)
        self._rw.pop(key, None)
        self._rearm.discard(key)

    def _sync(self) -> None:
        now = self._now()
        for s in self.deps.ha.all_states():
            eid = s["entity_id"]
            if s.get("state") != self._state.get(eid):
                self._state[eid] = s.get("state")
                self._since[eid] = min(_ts(s.get("last_changed")) or now, now)

    async def set_ignored(self, entity_id: str, ignored: bool) -> None:
        """Adds or removes the ignore label in HA and in the cache. KeyError: no entity registry entry."""
        await set_ignored(self.deps.ha, entity_id, ignored, self._registry)
        self._overrides[entity_id] = ignored
        if info := self._registry.get(entity_id):  # a refresh may have replaced the cache meanwhile
            label_ignored(info, ignored)

    async def _refresh(self) -> None:
        try:
            reg = await load_registry(self.deps.ha)
        except Exception:
            log.exception("sentinel registry refresh failed, keeping the previous one")
            return
        for eid, ignored in list(self._overrides.items()):
            if (info := reg.get(eid)) is None or (IGNORE_LABEL in info.labels) == ignored:
                del self._overrides[eid]
            else:
                label_ignored(info, ignored)
        self._registry, self._related = reg, {}

    async def _evaluate(self, count_misses: bool) -> list[tuple[str, Candidate, dict]]:
        """Submits safety and info candidates at once; returns the others, to be triaged."""
        states = {s["entity_id"]: s for s in self.deps.ha.all_states()}
        if not self.deps.ha.ready or not states:  # not connected, or the state cache is refilling
            return []
        local, st = self._local_now(), self.deps.settings
        snap = Snapshot(states, dict(self._since), self._now(), local,
                        quiet_end(local, st.quiet_hours_start, st.quiet_hours_end) is not None, self._registry)
        cands = []
        for det, fn in DETECTORS.items():
            if det in self.cfg.disabled_detectors:
                continue
            try:
                cands += fn(snap, self.cfg)
            except Exception:
                log.exception("sentinel detector %s failed", det)
        cands.sort(key=lambda c: c.detector != "safety_alarm")  # safety first
        seen, pending = set(), []
        for c in cands:
            key = f"{PREFIX}{c.detector}:{c.subject}"
            seen.add(key)
            if key in self._active and key not in self._rearm:
                self._active[key] = 0
                continue
            self._rearm.discard(key)
            self._active[key] = 0
            self._ents[key] = {*c.entities, *(r["entity_id"] for r in c.resolved_when)}
            self._rw[key] = [(r["entity_id"], r["state"]) for r in c.resolved_when]
            try:
                if await self.deps.store.is_suppressed(key) or key in self.esc.open_keys():
                    continue
                # safety is always urgente (never triaged nor capped); info can never call
                if c.detector == "safety_alarm" or c.level == "info":
                    await self.esc.submit(self._data(c, key), None)
                else:
                    pending.append((key, c, states))
            except Exception:
                log.exception("sentinel candidate %s failed, retrying next run", key)
                self._forget(key)
        if count_misses:
            await self._misses(seen, states)
        return pending

    async def _misses(self, seen: set[str], states: dict) -> None:
        open_keys = self.esc.open_keys()
        anyone_home = any(s.get("state") == "home" for e, s in states.items() if e.startswith("person."))
        for key in [k for k in self._active if k not in seen]:
            det, _, subject = key[len(PREFIX):].partition(":")
            if any((states.get(e) or {}).get("state", "unknown") in NOT_THERE for e in self._ents.get(key, ())):
                continue  # HA starting or device offline: a missing candidate proves nothing
            if det == "low_battery" and not self._battery_recovered(states.get(subject)):
                self._active[key] = 0  # hysteresis: 9%/10% flapping must not re-notify
                continue
            if det == "away_left_on" and not anyone_home:
                self._active[key] = 0  # once per away period, even if the items turn off and on again
                continue
            self._active[key] += 1
            if self._active[key] < MISSES_TO_CLOSE:
                continue
            self._forget(key)
            if key in open_keys and det not in NO_ENGINE_CLOSE:
                try:
                    await self.esc.resolve_key(key)
                except Exception:
                    log.exception("sentinel resolve %s failed", key)

    async def _triage(self, c: Candidate, states: dict) -> Candidate | None:
        store = self.deps.store
        ignored = await store.recent_requests(f"{PREFIX}{c.detector}:", "ignored", NEGATIVES)
        negatives = [f"{r.title}: {r.context}"[:NEGATIVE_CHARS] for r in ignored]
        reviewed = await self.triage.review(c, {e: states[e] for e in c.entities if e in states}, negatives,
                                            await self._automations(c.entities))
        if reviewed is None:
            log.info("sentinel triage discarded %s:%s", c.detector, c.subject)
        c = reviewed
        if c is None or c.level != "normale":
            return c
        if await store.count_requests(PREFIX, "normale", self._now() - WEEK) >= self.cfg.max_calls_per_week:
            log.info("sentinel weekly cap reached, %s:%s sent as info", c.detector, c.subject)
            c = replace(c, level="info")  # notify only, never a call
        return c

    async def _automations(self, entities: list[str]) -> dict[str, list[str]]:
        """Friendly names of the automations referencing each entity, the app's own alert rules excluded."""
        async def related(e: str) -> None:
            try:
                r = await self.deps.ha.command({"type": "search/related", "item_type": "entity", "item_id": e})
                self._related[e] = list((r or {}).get("automation") or [])
            except Exception as err:
                log.warning("sentinel search/related %s failed (%s)", e, type(err).__name__)
                self._related[e] = []  # not retried until the next registry refresh
        await asyncio.gather(*(related(e) for e in dict.fromkeys(entities) if e not in self._related))
        get, out = self.deps.ha.get_state, {}
        for e in entities:
            # .get: a refresh during the lookups may have reset the cache
            rules = [a for a in self._related.get(e, [])
                     if automations.LABEL not in getattr(self._registry.get(a), "labels", [])]
            if names := [((get(a) or {}).get("attributes") or {}).get("friendly_name") or a for a in rules]:
                out[e] = names
        return out

    def _battery_recovered(self, st: dict | None) -> bool:
        try:
            return float((st or {}).get("state")) >= self.cfg.battery_pct + BATTERY_REARM_MARGIN
        except (TypeError, ValueError):
            return False  # unavailable or gone: keep the key armed

    @staticmethod
    def _data(c: Candidate, key: str) -> dict:
        return {"title": c.title[:MAX_TITLE], "context": f"[Sentinel · {LABELS[c.detector]}] {c.context}"[:MAX_CONTEXT],
                "level": c.level, "entities": c.entities,
                # no auto_ok: runs only when Dario asks for it in the call, never from "Gestisci tu"
                "allowed_actions": [{"service": "climate.turn_off", "entity_id": e}
                                    for e in c.entities if e.startswith("climate.")],
                "resolved_when": c.resolved_when, "dedupe_key": key}

    async def _every(self, seconds: float, fn) -> None:
        while True:
            await asyncio.sleep(seconds)
            try:
                await fn()
            except Exception:
                log.exception("sentinel periodic task failed")

    def _spawn(self, coro) -> None:
        async def guard():
            try:
                await coro
            except Exception:
                log.exception("sentinel task failed")
        t = asyncio.create_task(guard())
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)
