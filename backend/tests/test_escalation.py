import asyncio
import time
from datetime import datetime, timedelta

import pytest

from hacall.bot import Deps
from hacall.escalation import Escalation, Timings, quiet_end
from hacall.settings import Settings
from hacall.store import Store
from tests.fake_push import FakePusher

T = Timings(normal_delay=0.05, retry_delay=0.05, min_interval=0.3)
DAY = datetime(2026, 11, 25, 12, 0)


async def wait_for(cond, timeout=3):
    for _ in range(int(timeout / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timeout")


class Clock:
    """Fake local time that moves with real time from a settable base."""
    def __init__(self, base=DAY):
        self.set(base)

    def set(self, base):
        self.base, self.t0 = base, time.monotonic()

    def __call__(self):
        return self.base + timedelta(seconds=time.monotonic() - self.t0)


class FakeHA:
    def __init__(self):
        self.states: dict[str, dict] = {}
        self.events, self.state_cbs = [], []
        self.services: list[tuple[str, str, dict]] = []

    def get_state(self, eid):
        return self.states.get(eid)

    def set(self, eid, state):
        self.states[eid] = {"entity_id": eid, "state": state}
        for cb in self.state_cbs:
            cb(eid)

    def add_event_listener(self, et, cb):
        self.events.append((et, cb))

    def add_state_listener(self, cb):
        self.state_cbs.append(cb)

    async def call_service(self, domain, service, data):
        self.services.append((domain, service, data))

    def automation_for_context(self, ctx):
        return "automation.src" if ctx == "ctx" else None


class FakeCalls:
    def __init__(self):
        self._active = None
        self.started: list[dict] = []
        self.added: list[tuple[str, str]] = []
        self.busy = False
        self.refuse = False  # add_to_call refuses (call ending)
        self._timers = {}  # call ids still ringing
        self.esc = None

    async def start_call(self, title, context, entities, allowed_actions, persona_id, voice_profile,
                         level="urgente", request_ids=(), links=()):
        if self.busy or self._active:
            raise RuntimeError("busy")
        self._active = f"c{len(self.started) + 1}"
        self._timers[self._active] = None
        self.started.append(dict(title=title, context=context, entities=entities, allowed_actions=allowed_actions,
                                 voice_profile=voice_profile, level=level, request_ids=list(request_ids),
                                 links=list(links),
                                 call_id=self._active))
        return self._active

    async def add_to_call(self, call_id, request):
        if call_id != self._active or self.refuse:
            return False
        self.added.append((call_id, request.id))
        next((c["request_ids"] for c in self.started if c["call_id"] == call_id), []).append(request.id)
        return True

    def answer(self):
        self._timers.pop(self._active, None)

    async def end(self, status, call_id=None):
        call_id = call_id or self._active
        self._timers.pop(call_id, None)
        c = next(c for c in self.started if c["call_id"] == call_id)
        self._active = None
        await self.esc._on_call_end(call_id, status, c["request_ids"])


def settings():
    return Settings(pairing_code="1", voice_profiles=[{"name": "p", "type": "openai_realtime"}],
                    default_voice_profile="p", ha_url="", ha_token="")


@pytest.fixture
async def env(tmp_path):
    store = await Store.open(tmp_path / "db.sqlite")
    await store.add_device("phone", "h")
    await store.set_fcm_token(1, "tok")
    envs = []

    async def make(clock=None, timings=T):
        e = type("Env", (), {})()
        e.store, e.ha, e.pusher, e.calls, e.clock = store, FakeHA(), FakePusher(), FakeCalls(), clock or Clock()
        e.deps = Deps(settings=settings(), store=store, ha=e.ha, pusher=e.pusher)
        e.esc = Escalation(e.deps, e.calls, timings, now=e.clock)
        e.calls.esc = e.esc
        await e.esc.start()
        envs.append(e)
        return e

    yield make
    for e in envs:
        e.esc.close()
    await store.close()


def types(e):
    return [p["type"] for _, p in e.pusher.data]


async def status(e, r):
    return (await e.store.get_request(r.id)).status


async def test_info_sends_notification_only(env):
    e = await env()
    r = await e.esc.submit({"title": "Info", "level": "info"}, None)
    assert r.status == "info_sent" and types(e) == ["alert"]
    assert e.pusher.data[0] == (["tok"], {"type": "alert", "request_id": r.id, "title": "Info", "context": "",
                                          "level": "info", "can_handle": "0"})
    await asyncio.sleep(0.15)
    assert e.calls.started == [] and await status(e, r) == "info_sent"


async def test_urgente_calls_immediately_and_notifies(env):
    e = await env()
    r = await e.esc.submit({"title": "Fumo", "context": "cucina", "level": "urgente", "entities": ["sensor.s"]}, None)
    assert types(e) == ["alert"]
    assert e.calls.started[0]["title"] == "Fumo" and e.calls.started[0]["level"] == "urgente"
    assert e.calls.started[0]["context"] == "- Fumo: cucina" and e.calls.started[0]["request_ids"] == [r.id]
    got = await e.store.get_request(r.id)
    assert (got.status, got.call_id) == ("calling", "c1")
    await e.calls.end("completed")
    assert await status(e, r) == "handled"


async def test_normale_calls_after_delay_if_no_response(env):
    e = await env()
    r = await e.esc.submit({"title": "Finestra"}, None)
    assert await status(e, r) == "notified" and e.calls.started == []
    await wait_for(lambda: e.calls.started)
    assert e.calls.started[0]["level"] == "normale" and await status(e, r) == "calling"


async def test_response_call_calls_now_even_in_quiet_hours(env):
    e = await env(Clock(datetime(2026, 11, 25, 23, 30)), Timings(10, 10, 10))
    r = await e.esc.submit({"title": "Finestra"}, None)
    got = await e.esc.respond(r.id, "call")
    assert len(e.calls.started) == 1 and got.status == "calling"


async def test_response_ignore_cancels_pending_call(env):
    e = await env()
    r = await e.esc.submit({"title": "Finestra"}, None)
    assert (await e.esc.respond(r.id, "ignore")).status == "ignored"
    await asyncio.sleep(0.15)
    assert e.calls.started == [] and await status(e, r) == "ignored"
    with pytest.raises(ValueError, match="not_open"):
        await e.esc.respond(r.id, "call")
    with pytest.raises(KeyError):
        await e.esc.respond("nope", "call")


async def test_resolved_before_delay_cancels_call_and_notification(env):
    e = await env(timings=Timings(0.2, 0.05, 0.3))
    e.ha.set("binary_sensor.finestra", "on")
    r = await e.esc.submit({"title": "Finestra", "resolved_when": [
        {"entity_id": "binary_sensor.finestra", "state": "off"}]}, None)
    e.ha.set("binary_sensor.finestra", "off")
    await wait_for(lambda: types(e) == ["alert", "alert_cancel"])
    assert e.pusher.data[1][1] == {"type": "alert_cancel", "request_id": r.id}
    await asyncio.sleep(0.3)
    assert e.calls.started == [] and await status(e, r) == "resolved"


async def test_resolved_missed_while_disconnected_resolves_on_next_state_event(env):
    e = await env(timings=Timings(0.2, 0.05, 0.3))
    e.ha.set("binary_sensor.finestra", "on")
    r = await e.esc.submit({"title": "Finestra", "resolved_when": [
        {"entity_id": "binary_sensor.finestra", "state": "off"}]}, None)
    e.ha.states["binary_sensor.finestra"]["state"] = "off"  # cache refreshed on reconnect, no event
    e.ha.set("sensor.other", "1")
    await wait_for(lambda: "alert_cancel" in types(e))
    assert await status(e, r) == "resolved"


async def test_resolved_when_already_true_on_arrival_never_notifies(env):
    e = await env()
    e.ha.set("binary_sensor.finestra", "off")
    r = await e.esc.submit({"title": "Finestra", "level": "urgente", "resolved_when": [
        {"entity_id": "binary_sensor.finestra", "state": "off"}]}, None)
    assert r.status == "resolved" and e.pusher.data == [] and e.calls.started == []


async def test_same_dedupe_key_updates_open_escalation(env):
    e = await env()
    r1 = await e.esc.submit({"title": "Finestra", "context": "1"}, "ctx")
    for i in range(5):
        r = await e.esc.submit({"title": "Finestra", "context": f"v{i}"}, "ctx")
        assert r.id == r1.id
    assert (await e.store.get_request(r1.id)).context == "v4"
    assert len(await e.store.list_requests(10, 0)) == 1 and types(e) == ["alert"]
    await wait_for(lambda: e.calls.started)
    await asyncio.sleep(0.15)
    assert len(e.calls.started) == 1 and e.calls.started[0]["context"] == "- Finestra: v4"
    # flapping while the call is up never starts a second escalation
    assert (await e.esc.submit({"title": "Finestra"}, "ctx")).id == r1.id


async def test_links_replaced_on_dedupe_and_passed_to_call(env):
    e = await env()
    a, b = {"title": "A", "uri": "app://a"}, {"title": "B", "uri": "https://b"}
    r1 = await e.esc.submit({"title": "Porta", "links": [a]}, "ctx")
    assert '"app://a"' in e.pusher.data[-1][1]["links"]
    r = await e.esc.submit({"title": "Porta", "links": [b]}, "ctx")
    assert r.id == r1.id and [l.uri for l in (await e.store.get_request(r1.id)).links] == ["https://b"]
    await wait_for(lambda: e.calls.started)
    assert [l.uri for l in e.calls.started[0]["links"]] == ["https://b"]


async def test_upgrade_to_urgente_escalates_now(env):
    e = await env(timings=Timings(10, 10, 10))
    r1 = await e.esc.submit({"title": "Acqua", "dedupe_key": "k"}, None)
    assert e.calls.started == []
    r = await e.esc.submit({"title": "Acqua", "dedupe_key": "k", "level": "urgente"}, None)
    assert r.id == r1.id and r.level == "urgente" and len(e.calls.started) == 1
    # a later normale update never downgrades
    assert (await e.esc.submit({"title": "Acqua", "dedupe_key": "k"}, None)).level == "urgente"


def test_quiet_end_crosses_midnight():
    assert quiet_end(datetime(2026, 11, 25, 23, 30), "23:00", "07:30") == datetime(2026, 11, 26, 7, 30)
    assert quiet_end(datetime(2026, 11, 26, 3, 0), "23:00", "07:30") == datetime(2026, 11, 26, 7, 30)
    assert quiet_end(datetime(2026, 11, 26, 7, 30), "23:00", "07:30") is None
    assert quiet_end(datetime(2026, 11, 26, 22, 59), "23:00", "07:30") is None
    assert quiet_end(datetime(2026, 11, 26, 13, 0), "12:00", "14:00") == datetime(2026, 11, 26, 14, 0)
    assert quiet_end(datetime(2026, 11, 26, 15, 0), "12:00", "14:00") is None


async def test_normale_in_quiet_hours_deferred_to_end(env):
    e = await env(Clock(datetime(2026, 11, 25, 23, 30)))
    r = await e.esc.submit({"title": "Finestra"}, None)
    await wait_for(lambda: e.esc._reqs[r.id].status == "waiting")
    await asyncio.sleep(0.1)
    assert e.calls.started == [] and await status(e, r) == "waiting"
    # just before the window ends: the call waits for 07:30, then rings
    e2 = await env(Clock(datetime(2026, 11, 26, 7, 29, 59, 700000)))
    r2 = await e2.esc.submit({"title": "Porta"}, None)
    await wait_for(lambda: e2.esc._reqs[r2.id].status == "waiting")
    assert e2.calls.started == []
    await wait_for(lambda: e2.calls.started)
    assert e2.clock() >= datetime(2026, 11, 26, 7, 30)


async def test_urgente_ignores_quiet_hours(env):
    e = await env(Clock(datetime(2026, 11, 25, 23, 30)))
    await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    assert len(e.calls.started) == 1


async def test_no_answer_retries_once_then_missed_notification(env):
    e = await env()
    r = await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    await e.calls.end("no_answer")
    assert await status(e, r) == "notified"
    await wait_for(lambda: len(e.calls.started) == 2)
    await e.calls.end("rejected")
    got = await e.store.get_request(r.id)
    assert got.status == "missed" and got.outcome
    assert e.pusher.data[-1][1] == {"type": "missed", "request_id": r.id, "title": "Fumo"}
    await asyncio.sleep(0.15)
    assert len(e.calls.started) == 2


async def test_dropped_counts_as_handled_failed_as_unanswered(env):
    e = await env()
    r = await e.esc.submit({"title": "A", "level": "urgente", "dedupe_key": "a"}, None)
    await e.calls.end("dropped")
    assert await status(e, r) == "handled"
    r2 = await e.esc.submit({"title": "B", "level": "urgente", "dedupe_key": "b"}, None)
    await e.calls.end("failed")
    assert await status(e, r2) == "notified"


async def test_two_due_normale_make_one_call(env):
    e = await env(Clock(datetime(2026, 11, 26, 7, 29, 59, 700000)))  # both held by quiet hours
    a = await e.esc.submit({"title": "A", "context": "ca", "entities": ["light.a"],
                            "allowed_actions": [{"service": "light.turn_off", "entity_id": "light.a"}]}, None)
    b = await e.esc.submit({"title": "B", "context": "cb", "entities": ["light.a", "light.b"]}, None)
    await wait_for(lambda: e.esc._reqs[a.id].status == e.esc._reqs[b.id].status == "waiting")
    await wait_for(lambda: e.calls.started)
    await asyncio.sleep(0.1)
    assert len(e.calls.started) == 1
    c = e.calls.started[0]
    assert c["title"] == "2 segnalazioni" and c["context"] == "- A: ca\n- B: cb"
    assert c["entities"] == ["light.a", "light.b"] and len(c["allowed_actions"]) == 1
    assert sorted(c["request_ids"]) == sorted([a.id, b.id])


async def test_urgente_absorbs_pending_normale(env):
    e = await env(timings=Timings(10, 10, 10))
    n = await e.esc.submit({"title": "Finestra"}, None)
    u = await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    assert len(e.calls.started) == 1 and e.calls.started[0]["request_ids"] == [u.id, n.id]
    assert e.calls.started[0]["level"] == "urgente"
    assert await status(e, n) == "calling"


async def test_min_interval_holds_second_non_urgent_call(env):
    e = await env()
    await e.esc.submit({"title": "A"}, None)
    await wait_for(lambda: e.calls.started)
    await e.calls.end("completed")
    t0 = time.monotonic()
    b = await e.esc.submit({"title": "B"}, None)
    await wait_for(lambda: e.esc._reqs[b.id].status == "waiting")
    assert len(e.calls.started) == 1
    await wait_for(lambda: len(e.calls.started) == 2)
    assert time.monotonic() - t0 >= 0.2


async def test_request_during_active_call_is_merged(env):
    e = await env(timings=Timings(10, 10, 10))
    await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    e.calls.answer()
    r = await e.esc.submit({"title": "Finestra"}, None)
    assert e.calls.added == [("c1", r.id)]
    got = await e.store.get_request(r.id)
    assert (got.status, got.call_id) == ("calling", "c1") and len(e.calls.started) == 1
    assert "alert_cancel" not in types(e)  # notification kept until the call ends
    await e.calls.end("completed")
    assert await status(e, r) == "handled" and types(e).count("alert_cancel") == 2


async def test_request_merged_into_active_call_is_retried_if_call_fails(env):
    e = await env(timings=Timings(10, 0.05, 10))
    await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    e.calls.answer()
    r = await e.esc.submit({"title": "Finestra"}, None)
    await e.calls.end("failed")  # e.g. torn down before the note was spoken
    await wait_for(lambda: len(e.calls.started) == 2)
    assert r.id in e.calls.started[1]["request_ids"]


async def test_suppressed_key_stores_suppressed_and_sends_nothing(env):
    e = await env()
    await e.store.add_suppression("k")
    r = await e.esc.submit({"title": "X", "dedupe_key": "k", "level": "urgente"}, None)
    assert r.status == "suppressed" and await status(e, r) == "suppressed"
    assert e.pusher.data == [] and e.calls.started == []


async def test_invalid_payload_is_ignored(env, caplog):
    e = await env()
    assert await e.esc.submit({"title": "x", "level": "boh"}, None) is None
    assert "level" in caplog.text and e.pusher.data == []


async def test_recover_reschedules_open_and_marks_calling_missed(env):
    e = await env(timings=Timings(10, 10, 10))
    pending = await e.esc.submit({"title": "Finestra", "dedupe_key": "p"}, None)
    calling = await e.esc.submit({"title": "Fumo", "dedupe_key": "c"}, None)
    e.esc.close()  # add-on stops mid-call; the pending escalation is due in the past after restart
    await e.store.update_request(calling.id, status="calling", call_id="c1")
    await e.store.update_request(pending.id, notified_at=time.time() - 60)
    e2 = await env()
    await wait_for(lambda: e2.calls.started)
    assert e2.calls.started[0]["request_ids"] == [pending.id]
    got = await e2.store.get_request(calling.id)
    assert got.status == "missed"
    assert e2.pusher.data[0][1] == {"type": "missed", "request_id": calling.id, "title": "Fumo"}
    await asyncio.sleep(0.1)
    assert len(e2.calls.started) == 1


async def test_call_busy_holds_request_as_waiting_until_call_ends(env):
    e = await env()
    e.calls.busy = True  # e.g. a call slot taken outside escalation, not mergeable
    r = await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    assert await status(e, r) == "waiting" and e.calls.started == []
    e.calls.busy = False
    await e.esc._on_call_end("other", "completed", [])
    await wait_for(lambda: e.calls.started)
    assert e.calls.started[0]["request_ids"] == [r.id]


async def test_request_merged_into_ringing_call_follows_its_outcome(env):
    e = await env(timings=Timings(10, 0.05, 10))
    await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    n = await e.esc.submit({"title": "Finestra"}, None)  # call c1 still ringing
    assert e.calls.added == [("c1", n.id)] and await status(e, n) == "calling"
    await e.calls.end("no_answer")
    await wait_for(lambda: len(e.calls.started) == 2)
    assert n.id in e.calls.started[1]["request_ids"]
    await e.calls.end("no_answer")
    assert await status(e, n) == "missed"
    assert {"type": "missed", "request_id": n.id, "title": "Finestra"} in [p for _, p in e.pusher.data]


async def test_waiting_behind_unmergeable_call_is_retried_without_call_end(env):
    e = await env()
    e.calls._active, e.calls.refuse = "ghost", True  # a start_call in flight that will fail without _end
    r = await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    assert await status(e, r) == "waiting"
    e.calls._active, e.calls.refuse = None, False
    await wait_for(lambda: e.calls.started)
    assert e.calls.started[0]["request_ids"] == [r.id]


async def test_unanswered_forced_call_retries_in_quiet_hours(env):
    e = await env(Clock(datetime(2026, 11, 25, 23, 30)), Timings(10, 0.05, 10))
    r = await e.esc.submit({"title": "Finestra"}, None)
    await e.esc.respond(r.id, "call")
    await e.calls.end("no_answer")
    await wait_for(lambda: len(e.calls.started) == 2)


async def test_ignore_after_resolve_is_not_open(env):
    e = await env(timings=Timings(10, 10, 10))
    e.ha.set("binary_sensor.f", "on")
    r = await e.esc.submit({"title": "F", "resolved_when": [{"entity_id": "binary_sensor.f", "state": "off"}]}, None)
    stale = e.esc._reqs[r.id]
    e.ha.set("binary_sensor.f", "off")
    await wait_for(lambda: r.id not in e.esc._reqs)
    e.esc._reqs[r.id] = stale  # respond looked it up just before the resolve
    async with e.esc._lock:
        task = asyncio.create_task(e.esc.respond(r.id, "ignore"))
        await asyncio.sleep(0.01)
        e.esc._reqs.pop(r.id)
    with pytest.raises(ValueError, match="not_open"):
        await task
    assert types(e).count("alert_cancel") == 1


ACTIONS = [{"service": "light.turn_off", "entity_id": "light.a", "auto_ok": True, "data": {"x": 1}},
           {"service": "cover.close_cover", "entity_id": "cover.g", "auto_ok": True},
           {"service": "switch.turn_off", "entity_id": "switch.s"}]


async def test_handle_runs_only_auto_ok_non_critical(env):
    e = await env()
    r = await e.esc.submit({"title": "T", "allowed_actions": ACTIONS}, None)
    await e.esc.respond(r.id, "handle")
    assert e.ha.services == [("light", "turn_off", {"x": 1, "entity_id": "light.a"})]
    got = await e.store.get_request(r.id)
    assert got.status == "auto_handled" and got.outcome.startswith("Eseguito: light.turn_off")
    assert types(e) == ["alert", "result"]
    with pytest.raises(ValueError):
        await e.esc.respond(r.id, "handle")


async def test_alert_can_handle_flag(env):
    e = await env()
    await e.esc.submit({"title": "A", "allowed_actions": ACTIONS}, None)
    await e.esc.submit({"title": "B", "allowed_actions": ACTIONS[2:]}, None)
    assert [p["can_handle"] for _, p in e.pusher.data] == ["1", "0"]


async def test_suppress_disables_source_automation(env):
    e = await env()
    r = await e.esc.submit({"title": "T", "dedupe_key": "k"}, "ctx")
    await e.esc.respond(r.id, "suppress")
    assert e.ha.services == [("automation", "turn_off", {"entity_id": "automation.src"})]
    # reversible: no suppression row, re-enabling the automation in HA restores the calls
    assert await status(e, r) == "suppressed" and not await e.store.is_suppressed("k")
    assert types(e) == ["alert", "alert_cancel"]
    await e.esc.respond(r.id, "suppress")  # allowed on closed requests


async def test_suppress_without_automation_stores_suppression(env):
    e = await env()
    r = await e.esc.submit({"title": "T", "dedupe_key": "k"}, None)
    await e.esc.respond(r.id, "suppress")
    assert e.ha.services == [] and await e.store.is_suppressed("k")
    assert (await e.esc.submit({"title": "T", "dedupe_key": "k"}, None)).status == "suppressed"


async def test_richiama_after_missed_calls_again(env):
    e = await env(Clock(datetime(2026, 11, 25, 23, 30)), Timings(10, 0.05, 10))
    r = await e.esc.submit({"title": "Fumo", "level": "urgente"}, None)
    await e.calls.end("no_answer")
    await wait_for(lambda: len(e.calls.started) == 2)
    await e.calls.end("no_answer")
    assert await status(e, r) == "missed"
    got = await e.esc.respond(r.id, "call")
    assert len(e.calls.started) == 3 and got.status == "calling"
    assert e.calls.started[2]["request_ids"] == [r.id]
    await e.calls.end("completed")
    assert await status(e, r) == "handled"


async def test_chiamami_on_info_calls_even_in_quiet_hours(env):
    e = await env(Clock(datetime(2026, 11, 25, 23, 30)), Timings(10, 10, 10))
    r = await e.esc.submit({"title": "Info", "level": "info"}, None)
    got = await e.esc.respond(r.id, "call")
    assert len(e.calls.started) == 1 and got.status == "calling"
    assert e.calls.started[0]["request_ids"] == [r.id]


async def test_gestisci_tu_on_info_runs_actions(env):
    e = await env()
    r = await e.esc.submit({"title": "Info", "level": "info", "allowed_actions": ACTIONS}, None)
    await e.esc.respond(r.id, "handle")
    assert e.ha.services == [("light", "turn_off", {"x": 1, "entity_id": "light.a"})]
    assert await status(e, r) == "auto_handled" and types(e) == ["alert", "result"]
    with pytest.raises(ValueError, match="not_open"):
        await e.esc.respond(r.id, "handle")


async def test_call_on_ignored_request_is_not_open(env):
    e = await env(timings=Timings(10, 10, 10))
    r = await e.esc.submit({"title": "F"}, None)
    await e.esc.respond(r.id, "ignore")
    with pytest.raises(ValueError, match="not_open"):
        await e.esc.respond(r.id, "call")
    assert e.calls.started == []


async def test_handle_rejects_critical_and_mismatched_domains(env):
    from hacall.requests import CallRequest
    from hacall.tools import AllowedAction as A
    from hacall.escalation import eligible_actions
    acts = [A("light.turn_off", "light.a", auto_ok=True)]
    bad = [A("Cover.close_cover", "cover.g", auto_ok=True),  # critical service, mixed case
           A("light.turn_off", "lock.door", auto_ok=True),  # harmless service on a critical entity
           A("switch.turn_on", "switch.serranda_garage", auto_ok=True),  # opens the house, whatever the options
           A("automation.turn_off", "automation.a", auto_ok=True),
           A("light.turn_off", "switch.s", auto_ok=True)]  # domain mismatch
    r = CallRequest(id="x", title="t", context="", level="normale", dedupe_key="k", created_at=0,
                    allowed_actions=acts + bad)
    e = await env()
    s = e.deps.settings
    s.critical_domains = ["Lock", "cover"]
    assert eligible_actions(r, s) == acts


async def test_open_keys_and_resolve_key(env):
    e = await env(timings=Timings(10, 10, 10))
    r = await e.esc.submit({"title": "Finestra", "dedupe_key": "sentinel:w:f"}, None)
    await e.esc.submit({"title": "Info", "level": "info", "dedupe_key": "i"}, None)
    assert e.esc.open_keys() == {"sentinel:w:f"}  # info is never open
    assert await e.esc.resolve_key("nope") is False
    assert await e.esc.resolve_key("sentinel:w:f") is True
    assert e.esc.open_keys() == set() and await status(e, r) == "resolved"
    assert types(e) == ["alert", "alert", "alert_cancel"]


async def test_resolve_key_never_closes_a_call_in_progress(env):
    e = await env()
    r = await e.esc.submit({"title": "Fumo", "level": "urgente", "dedupe_key": "sentinel:s:x"}, None)
    assert await status(e, r) == "calling"
    assert await e.esc.resolve_key("sentinel:s:x") is False
    assert await status(e, r) == "calling"
    await e.calls.end("completed")
