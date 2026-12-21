import asyncio
import time
from datetime import datetime

import pytest

from hacall.bot import Deps
from hacall.escalation import Escalation, Timings, eligible_actions
from hacall.ha import HAClient
from hacall.requests import parse_request
from hacall.sentinel.detectors import Candidate, SentinelConfig
from hacall.sentinel.engine import Sentinel
from hacall.settings import Settings
from hacall.store import Store
from hacall.tools import CallScope, ToolPolicy
from tests.fake_ha import TOKEN
from tests.test_escalation import FakeCalls

WIN, CLIMA = "binary_sensor.f", "climate.c"
KEY = f"sentinel:window_open_climate:{WIN}"
NOON = datetime(2026, 11, 26, 12, 0)


async def wait_for(cond, timeout=3):
    for _ in range(int(timeout / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timeout")


class Clock:
    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t

    def advance(self, minutes):
        self.t += minutes * 60


class FakeEsc:
    def __init__(self):
        self.subs, self.open, self.resolved = [], set(), []

    def open_keys(self):
        return set(self.open)

    async def submit(self, data, context_id):
        self.subs.append(data)
        self.open.add(data["dedupe_key"])
        return data

    async def resolve_key(self, key):
        self.resolved.append(key)
        self.open.discard(key)
        return True


class PassTriage:
    def __init__(self):
        self.calls = []

    async def review(self, c, states, negatives, automations=None):
        self.calls.append(c)
        return c


def kitchen(fake_ha, registry=True):
    fake_ha.add_state(WIN, "on", {"device_class": "window", "friendly_name": "Finestra"})
    fake_ha.add_state(CLIMA, "heat")
    if registry:
        fake_ha.areas = [{"area_id": "cucina", "name": "Cucina"}]
        fake_ha.entity_registry = [{"entity_id": WIN, "area_id": "cucina"}, {"entity_id": CLIMA, "area_id": "cucina"}]


@pytest.fixture
async def env(fake_ha, tmp_path):
    store = await Store.open(tmp_path / "db.sqlite")
    ha = HAClient(fake_ha.url, TOKEN, backoff_base=0.01)
    made = []

    async def make(cfg=None, local_now=lambda: NOON, esc=None, interval=3600.0):
        if not made:  # connect after the test seeded its states
            await ha.start()
        e = type("Env", (), {})()
        e.fake, e.ha, e.store, e.clock = fake_ha, ha, store, Clock()
        settings = Settings(pairing_code="1", voice_profiles=[{"name": "p", "type": "openai_realtime"}],
                            default_voice_profile="p", ha_url="", ha_token="")
        deps = Deps(settings=settings, store=store, ha=ha, pusher=None)
        e.esc, e.triage = esc or FakeEsc(), PassTriage()
        if callable(e.esc):  # factory for a real Escalation
            e.esc = e.esc(deps)
            await e.esc.start()
        e.s = Sentinel(deps, e.esc, e.triage, cfg or SentinelConfig(), now=e.clock, local_now=local_now,
                       interval=interval)
        await e.s.start()
        await booted(e)
        made.append(e)
        return e

    yield make
    for e in made:
        e.s.close()
        getattr(e.esc, "close", lambda: None)()
    await ha.stop()
    await store.close()


async def booted(e, loops=2):
    """start() loads the registry and runs the first evaluation in background; only the loops stay."""
    await wait_for(lambda: len(e.s._bg) <= loops)


async def set_state(e, eid, state, attrs=None):
    await e.fake.set_state(eid, state, attrs)
    await wait_for(lambda: e.ha.get_state(eid) == e.fake.states[eid])


async def test_window_duration_resets_on_close(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    e.clock.advance(14)
    await e.s.evaluate()
    await set_state(e, WIN, "off", {"device_class": "window"})
    e.clock.advance(1 / 60)
    await set_state(e, WIN, "on", {"device_class": "window"})
    e.clock.advance(14)
    await e.s.evaluate()
    assert e.esc.subs == []
    e.clock.advance(1.5)
    await e.s.evaluate()
    assert [d["dedupe_key"] for d in e.esc.subs] == [KEY]


async def test_candidate_submitted_once_while_open(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    e.clock.advance(16)
    await e.s.evaluate()
    await e.s.evaluate()
    assert len(e.esc.subs) == 1 and len(e.triage.calls) == 1
    e.esc.open.clear()  # Dario ignored it: the window still open is not re-notified
    await e.s.evaluate()
    assert len(e.esc.subs) == 1
    await set_state(e, WIN, "off", {"device_class": "window"})
    await e.s.evaluate()
    await e.s.evaluate()
    await set_state(e, WIN, "on", {"device_class": "window"})
    e.clock.advance(16)
    await e.s.evaluate()
    assert len(e.esc.subs) == 2  # a new occurrence


async def test_suppressed_key_skipped_before_triage(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    await e.store.add_suppression(KEY)
    e.clock.advance(16)
    await e.s.evaluate()
    assert e.triage.calls == [] and e.esc.subs == []


async def test_open_key_skipped_before_triage(fake_ha, env):
    kitchen(fake_ha)
    esc = FakeEsc()
    esc.open.add(KEY)
    e = await env(esc=esc)
    e.clock.advance(16)
    await e.s.evaluate()
    assert e.triage.calls == [] and e.esc.subs == []


async def test_disabled_detector_not_run(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("binary_sensor.fumo", "on", {"device_class": "smoke"})
    e = await env(SentinelConfig(disabled_detectors=["window_open_climate"]))
    e.clock.advance(16)
    await e.s.evaluate()
    assert [(d["dedupe_key"], d["level"]) for d in e.esc.subs] == [("sentinel:safety_alarm:binary_sensor.fumo",
                                                                     "urgente")]


async def test_sentinel_disabled_does_nothing(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("binary_sensor.fumo", "on", {"device_class": "smoke"})
    e = await env(SentinelConfig(enabled=False))
    e.clock.advance(16)
    await e.s.evaluate()
    assert e.esc.subs == [] and e.ha._state_listeners == [] and e.ha._connect_listeners == []


async def test_attribute_change_keeps_since(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    e.clock.advance(10)
    await set_state(e, WIN, "on", {"device_class": "window", "battery": 80})
    e.clock.advance(6)
    await e.s.evaluate()
    assert [d["dedupe_key"] for d in e.esc.subs] == [KEY]


async def test_registry_refresh_on_reconnect(fake_ha, env):
    kitchen(fake_ha, registry=False)
    e = await env()
    e.clock.advance(16)
    await e.s.evaluate()
    assert e.esc.subs == []  # no area known: the window detector is silent
    kitchen(fake_ha)
    await fake_ha.drop_connections()
    await wait_for(lambda: e.esc.subs)  # the reconnect evaluates at once, with the refreshed registry
    assert [d["dedupe_key"] for d in e.esc.subs] == [KEY]


async def test_state_change_triggers_evaluation(fake_ha, env):
    e = await env()
    await set_state(e, "binary_sensor.fumo", "on", {"device_class": "smoke"})
    await wait_for(lambda: e.esc.subs)
    assert e.esc.subs[0]["dedupe_key"] == "sentinel:safety_alarm:binary_sensor.fumo"


async def test_periodic_evaluation(fake_ha, env):
    fake_ha.add_state("binary_sensor.fumo", "on", {"device_class": "smoke"})
    e = await env(interval=0.05)
    await wait_for(lambda: e.esc.subs)


async def test_engine_closes_after_two_evaluations_without_candidate(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    e.clock.advance(16)
    await e.s.evaluate()
    # climate off: resolved_when (window off) is not met, the detector no longer fires
    await set_state(e, CLIMA, "off")
    await e.s.evaluate()
    assert e.esc.resolved == []
    await e.s.evaluate()
    assert e.esc.resolved == [KEY]


async def test_open_sentinel_keys_adopted_on_start(fake_ha, env):
    fake_ha.add_state("light.x", "off")
    esc = FakeEsc()
    esc.open |= {"sentinel:critical_unavailable:lock.l", "automation.x"}
    e = await env(esc=esc)
    await e.s.evaluate()
    await e.s.evaluate()
    assert e.esc.resolved == ["sentinel:critical_unavailable:lock.l"]


async def test_submit_data_shape_and_clipping(fake_ha, env):
    kitchen(fake_ha)
    e = await env()

    async def long(c, states, negatives, automations=None):
        assert set(states) == {WIN, CLIMA} and negatives == []
        return Candidate(c.detector, "info", c.subject, "T" * 300, "C" * 3000, c.entities, c.resolved_when)
    e.triage.review = long
    e.clock.advance(16)
    await e.s.evaluate()
    [d] = e.esc.subs
    assert d["context"].startswith("[Sentinel · Finestra aperta con clima acceso] CCC")
    assert len(d["title"]) == 120 and len(d["context"]) == 2000
    assert d["allowed_actions"] == [{"service": "climate.turn_off", "entity_id": CLIMA}]
    assert d["level"] == "info" and d["dedupe_key"] == KEY
    assert set(d["entities"]) == {WIN, CLIMA} and d["resolved_when"] == [{"entity_id": WIN, "state": "off"}]
    parse_request(d, None, 0.0)  # accepted as is


async def test_call_may_turn_off_only_the_reported_climate(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("climate.altro", "heat")
    e = await env()
    e.clock.advance(16)
    await e.s.evaluate()
    r = parse_request(e.esc.subs[0], None, 0.0)
    settings = e.s.deps.settings
    policy = ToolPolicy(settings, CallScope(entities=r.entities, allowed_actions=r.allowed_actions))
    assert policy.check_call("climate", "turn_off", CLIMA, {}) == "ok"
    assert policy.check_call("climate", "turn_off", "climate.altro", {}) == "forbidden"
    assert eligible_actions(r, settings) == []  # "Gestisci tu" still runs nothing without a call


async def test_night_from_quiet_hours(fake_ha, env):
    fake_ha.add_state("cover.g", "open", {"device_class": "garage"})
    day = await env()
    day.clock.advance(11)
    await day.s.evaluate()
    assert day.esc.subs == []
    night = await env(local_now=lambda: datetime(2026, 11, 26, 3, 0))
    night.clock.advance(11)
    await night.s.evaluate()
    assert [d["dedupe_key"] for d in night.esc.subs] == ["sentinel:door_open_night:cover.g"]


def test_config_from_settings():
    s = Settings(pairing_code="1", voice_profiles=[{"name": "p", "type": "openai_realtime"}],
                 default_voice_profile="p", ha_url="", ha_token="",
                 sentinel_window_open_min=5, sentinel_disabled_detectors=["low_battery"])
    cfg = SentinelConfig.from_settings(s)
    assert cfg == SentinelConfig(window_open_min=5, disabled_detectors=["low_battery"])


async def test_door_open_night_not_engine_closed_when_night_ends(fake_ha, env):
    fake_ha.add_state("cover.g", "open", {"device_class": "garage"})
    clock = {"t": datetime(2026, 11, 26, 2, 0)}
    calls = FakeCalls()
    e = await env(local_now=lambda: clock["t"],
                  esc=lambda deps: Escalation(deps, calls, Timings(3600, 3600, 3600), now=lambda: clock["t"]))
    e.clock.advance(11)
    await e.s.evaluate()
    [r] = await e.store.open_requests()
    assert r.dedupe_key == "sentinel:door_open_night:cover.g"
    clock["t"] = datetime(2026, 11, 26, 8, 0)  # night over, door still open
    for _ in range(3):
        await e.s.evaluate()
    assert (await e.store.get_request(r.id)).status == "notified"
    await set_state(e, "cover.g", "closed", {"device_class": "garage"})
    await wait_for(lambda: e.esc.open_keys() == set())
    assert (await e.store.get_request(r.id)).status == "resolved"  # via resolved_when


async def test_no_evaluation_while_state_cache_refills(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    e.clock.advance(16)
    await e.s.evaluate()
    assert len(e.esc.subs) == 1
    e.ha.ready = False  # as during a reconnect, before get_states completes
    e.ha._states.pop(WIN)
    await e.s.evaluate()
    await e.s.evaluate()
    assert e.esc.resolved == [] and KEY in e.s._active
    e.ha.ready = True
    await e.s.evaluate()
    await e.s.evaluate()
    assert e.esc.resolved == []  # WIN still missing from the cache: not a miss
    await set_state(e, CLIMA, "off")
    await set_state(e, WIN, "on", {"device_class": "window"})
    await e.s.evaluate()
    await e.s.evaluate()
    assert e.esc.resolved == [KEY]


async def test_candidate_failure_retried_without_aborting_run(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("binary_sensor.fumo", "on", {"device_class": "smoke"})
    e = await env()
    orig, fails = e.triage.review, [KEY]

    async def flaky(c, states, negatives, automations=None):
        if f"sentinel:{c.detector}:{c.subject}" in fails:
            fails.clear()
            raise RuntimeError("llm down")
        return await orig(c, states, negatives)
    e.triage.review = flaky
    e.clock.advance(16)
    await e.s.evaluate()
    assert [d["dedupe_key"] for d in e.esc.subs] == ["sentinel:safety_alarm:binary_sensor.fumo"]
    await e.s.evaluate()
    assert [d["dedupe_key"] for d in e.esc.subs][1:] == [KEY]


async def test_low_battery_rearms_only_well_above_threshold(fake_ha, env):
    fake_ha.add_state("lock.l", "locked")
    fake_ha.add_state("sensor.b", "9", {"device_class": "battery"})
    fake_ha.entity_registry = [{"entity_id": "lock.l", "device_id": "d1"}, {"entity_id": "sensor.b", "device_id": "d1"}]
    e = await env()
    await e.s.evaluate()
    assert len(e.esc.subs) == 1 and e.esc.subs[0]["level"] == "info"
    for v in ("10", "12", "9"):  # flapping around the threshold
        await set_state(e, "sensor.b", v, {"device_class": "battery"})
        for _ in range(3):
            await e.s.evaluate()
    assert len(e.esc.subs) == 1
    await set_state(e, "sensor.b", "15", {"device_class": "battery"})
    await e.s.evaluate()
    await e.s.evaluate()
    await set_state(e, "sensor.b", "8", {"device_class": "battery"})
    await e.s.evaluate()
    assert len(e.esc.subs) == 2


async def test_only_safety_domains_kick_and_bursts_merge(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("light.l", "off")
    e = await env()
    runs = []
    orig = e.s._evaluate

    async def counting(count_misses):
        runs.append(count_misses)
        return await orig(count_misses)
    e.s._evaluate = counting
    e.clock.advance(1)
    await set_state(e, "light.l", "on")
    assert e.s._since["light.l"] == e.clock()  # duration tracked for every entity
    await asyncio.sleep(1.3)
    assert runs == []  # not a kick domain: the periodic tick covers it
    for v in ("off", "on", "off", "on"):
        await set_state(e, WIN, v, {"device_class": "window"})
    await wait_for(lambda: runs)
    await asyncio.sleep(1.3)
    assert runs == [False]


class GateTriage(PassTriage):
    def __init__(self):
        super().__init__()
        self.gate = asyncio.Event()

    async def review(self, c, states, negatives, automations=None):
        self.calls.append(c)
        await self.gate.wait()
        return c


async def test_slow_triage_does_not_delay_safety(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("binary_sensor.fumo", "on", {"device_class": "smoke"})
    e = await env()
    e.s.triage = e.triage = GateTriage()
    e.clock.advance(16)
    run = asyncio.create_task(e.s.evaluate())
    await wait_for(lambda: e.triage.calls)  # window candidate stuck in triage
    assert [d["dedupe_key"] for d in e.esc.subs] == ["sentinel:safety_alarm:binary_sensor.fumo"]
    # a new alarm while the triage is still pending goes through the event kick, not behind it
    await set_state(e, "binary_sensor.gas", "on", {"device_class": "gas"})
    await wait_for(lambda: len(e.esc.subs) == 2)
    assert e.esc.subs[1]["dedupe_key"] == "sentinel:safety_alarm:binary_sensor.gas" and not run.done()
    e.triage.gate.set()
    await run
    assert [d["dedupe_key"] for d in e.esc.subs][2:] == [KEY]


async def test_triage_discard_logged(fake_ha, env, caplog):
    kitchen(fake_ha)
    e = await env()

    async def no(c, states, negatives, automations=None):
        return None
    e.triage.review = no
    e.clock.advance(16)
    with caplog.at_level("INFO", logger="hacall.sentinel.engine"):
        await e.s.evaluate()
    assert e.esc.subs == [] and f"discarded window_open_climate:{WIN}" in caplog.text


async def test_unavailable_entity_does_not_count_as_miss(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    e.clock.advance(16)
    await e.s.evaluate()
    await set_state(e, CLIMA, "unavailable")  # HA restarting: the detector stops firing
    for _ in range(3):
        await e.s.evaluate()
    assert e.esc.resolved == [] and KEY in e.s._active
    await set_state(e, CLIMA, "off")
    await e.s.evaluate()
    await e.s.evaluate()
    assert e.esc.resolved == [KEY]


def battery_lock(fake_ha):
    fake_ha.add_state("lock.l", "locked")
    fake_ha.add_state("sensor.b", "9", {"device_class": "battery"})
    fake_ha.entity_registry = [{"entity_id": "lock.l", "device_id": "d1"}, {"entity_id": "sensor.b", "device_id": "d1"}]


async def test_info_skips_triage(fake_ha, env):
    battery_lock(fake_ha)
    e = await env()
    await e.s.evaluate()
    assert [d["level"] for d in e.esc.subs] == ["info"] and e.triage.calls == []


@pytest.mark.parametrize("status,age_h,resent", [("info_sent", 1, False), ("ignored", 23, False),
                                                 ("resolved", 1, True), ("info_sent", 25, True)])
async def test_recent_keys_seeded_from_store_on_start(fake_ha, env, tmp_path, status, age_h, resent):
    from hacall.requests import CallRequest, Condition
    store = await Store.open(tmp_path / "seed.sqlite")
    await store.add_request(CallRequest(id="r1", title="t", context="c", level="info",
                                        dedupe_key="sentinel:low_battery:sensor.b",
                                        created_at=time.time() - age_h * 3600, entities=["sensor.b"],
                                        resolved_when=[Condition("lock.l", "locked")], status=status))
    await store.close()
    e = await env()  # nothing to report yet: the start-up evaluation submits nothing
    battery_lock(fake_ha)
    await set_state(e, "lock.l", "locked")
    await set_state(e, "sensor.b", "9", {"device_class": "battery"})
    e.s.deps.store = await Store.open(tmp_path / "seed.sqlite")
    await e.s.start()  # restart against the seeded store
    await booted(e, loops=4)
    await e.s.evaluate()
    assert bool(e.esc.subs) is resent
    if not resent:
        assert e.s._ents["sentinel:low_battery:sensor.b"] == {"sensor.b", "lock.l"}
    await e.s.deps.store.close()


async def test_away_left_on_once_per_away_period(fake_ha, env):
    fake_ha.add_state("person.dario", "Lavoro")
    fake_ha.add_state("light.l", "on")
    e = await env()
    away = "sentinel:away_left_on:home"
    e.clock.advance(11)
    await e.s.evaluate()
    assert [d["dedupe_key"] for d in e.esc.subs] == [away]
    await set_state(e, "light.l", "off")
    for _ in range(3):
        await e.s.evaluate()
    await set_state(e, "light.l", "on")
    await e.s.evaluate()
    assert len(e.esc.subs) == 1 and e.esc.resolved == []  # same away period: no re-fire
    await set_state(e, "person.dario", "home")
    await e.s.evaluate()
    await e.s.evaluate()
    assert e.esc.resolved == [away] and away not in e.s._active
    await set_state(e, "person.dario", "not_home")
    e.clock.advance(11)
    await e.s.evaluate()
    assert len(e.esc.subs) == 2  # a new away period


async def test_safety_alarm_refiring_before_engine_close_is_realerted(fake_ha, env):
    fumo = "binary_sensor.fumo"
    fake_ha.add_state(fumo, "on", {"device_class": "smoke"})
    e = await env()
    await e.s.evaluate()
    assert len(e.esc.subs) == 1
    await set_state(e, fumo, "off", {"device_class": "smoke"})
    e.esc.open.clear()  # Escalation closed it via resolved_when
    await e.s.evaluate()  # one miss only: the engine has not closed the key yet
    await set_state(e, fumo, "on", {"device_class": "smoke"})
    for _ in range(3):
        await e.s.evaluate()
    assert len(e.esc.subs) == 2


async def test_first_evaluation_runs_at_start(fake_ha, env):
    fake_ha.add_state("binary_sensor.fumo", "on", {"device_class": "smoke"})
    e = await env()
    await wait_for(lambda: e.esc.subs)


async def test_ignore_during_registry_refresh_survives(fake_ha, env, monkeypatch):
    from hacall.sentinel import engine
    from hacall.sentinel.registry import IGNORE_LABEL
    kitchen(fake_ha)
    e = await env()
    real, loaded, gate = engine.load_registry, asyncio.Event(), asyncio.Event()

    async def slow(ha):
        reg = await real(ha)  # read before the PUT
        loaded.set()
        await gate.wait()
        return reg
    monkeypatch.setattr(engine, "load_registry", slow)
    refresh = asyncio.create_task(e.s._refresh())
    await loaded.wait()
    await e.s.set_ignored(WIN, True)
    gate.set()
    await refresh
    assert IGNORE_LABEL in e.s._registry[WIN].labels
    e.clock.advance(16)
    await e.s.evaluate()
    assert e.esc.subs == []
    monkeypatch.setattr(engine, "load_registry", real)
    await e.s._refresh()  # HA now agrees: the override is dropped
    assert IGNORE_LABEL in e.s._registry[WIN].labels and e.s._overrides == {}
