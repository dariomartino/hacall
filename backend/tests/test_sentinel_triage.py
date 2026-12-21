import asyncio

from hacall.requests import parse_request
from hacall.sentinel.detectors import Candidate
from hacall.sentinel.triage import Triage
from tests.test_sentinel_engine import KEY, env, kitchen, set_state, wait_for  # noqa: F401 (env is a fixture)

SMOKE = "binary_sensor.fumo"


class FakeLLM:
    def __init__(self, reply=None, error=None, delay=0.0):
        self.reply, self.error, self.delay, self.calls = reply, error, delay, []

    async def json(self, system, user):
        self.calls.append((system, user))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.reply


def cand(level="normale", detector="window_open_climate"):
    return Candidate(detector, level, "binary_sensor.f", "Finestra aperta in Cucina", "Template", ["binary_sensor.f"],
                     [{"entity_id": "binary_sensor.f", "state": "off"}])


async def test_triage_knows_climatizzatori_from_termosifoni():
    llm = FakeLLM({"confirm": True})
    await Triage(llm, 20).review(cand(), {}, [])
    assert "Climatizzatori" in llm.calls[0][0] and "termosifoni" in llm.calls[0][0]


async def test_triage_discard():
    llm = FakeLLM({"confirm": False, "level": "normale", "context": "x"})
    assert await Triage(llm, 20).review(cand(), {}, []) is None


async def test_triage_level_clamped_to_detector():
    llm = FakeLLM({"confirm": True, "level": "urgente", "context": "Finestra aperta da 20 minuti, clima acceso."})
    c = await Triage(llm, 20).review(cand(), {}, [])
    assert c.level == "normale" and c.context == "Finestra aperta da 20 minuti, clima acceso."
    llm.reply = {"confirm": True, "level": "info", "context": "C" * 900}
    c = await Triage(llm, 20).review(cand(), {}, [])
    assert c.level == "info" and len(c.context) == 500
    llm.reply = {"confirm": True, "level": "boh", "context": ""}  # bad fields: detector level and template
    c = await Triage(llm, 20).review(cand(), {}, [])
    assert c.level == "normale" and c.context == "Template"
    for bad in (["urgente"], {"x": 1}, None, 3):  # unhashable or wrong type: no TypeError, detector level
        llm.reply = {"confirm": True, "level": bad, "context": "ok"}
        c = await Triage(llm, 20).review(cand(), {}, [])
        assert c.level == "normale" and c.context == "ok"


async def test_triage_fail_open_and_budget():
    assert (await Triage(None, 20).review(cand(), {}, [])) == cand()
    for llm in (FakeLLM(error=RuntimeError("down")), FakeLLM(reply=["not", "a", "dict"])):
        assert (await Triage(llm, 20).review(cand(), {}, [])) == cand()
    t = {"t": 1000.0}
    llm = FakeLLM({"confirm": False, "level": "info", "context": "x"})
    tr = Triage(llm, 2, now=lambda: t["t"])
    assert await tr.review(cand(), {}, []) is None
    assert await tr.review(cand(), {}, []) is None
    assert await tr.review(cand(), {}, []) == cand()  # budget exhausted: passes without the LLM
    assert len(llm.calls) == 2
    t["t"] += 3601
    assert await tr.review(cand(), {}, []) is None  # the hour rolled over
    assert len(llm.calls) == 3


async def test_triage_timeout_fails_open(monkeypatch):
    monkeypatch.setattr("hacall.sentinel.triage.TIMEOUT", 0.05)
    llm = FakeLLM({"confirm": False}, delay=1.0)
    assert await Triage(llm, 20).review(cand(), {}, []) == cand()


async def _seed(store, n, created_at, level="normale", status="notified", key=KEY):
    for _ in range(n):
        r = parse_request({"title": "t", "level": level, "dedupe_key": key}, None, created_at)
        r.status = status
        await store.add_request(r)


async def test_safety_alarm_bypasses_triage_and_cap(fake_ha, env):
    fake_ha.add_state(SMOKE, "off", {"device_class": "smoke"})
    e = await env()
    llm = FakeLLM({"confirm": False, "level": "info", "context": "x"})
    e.s.triage = Triage(llm, 20)
    await _seed(e.store, 5, e.clock())  # cap long exceeded
    await set_state(e, SMOKE, "on", {"device_class": "smoke"})
    await wait_for(lambda: e.esc.subs)
    assert e.esc.subs[0]["level"] == "urgente" and llm.calls == []


async def test_weekly_cap_downgrades_to_info(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    now = e.clock()
    await _seed(e.store, 1, now - 3600)
    await _seed(e.store, 3, now - 8 * 86400)  # outside the rolling week
    await _seed(e.store, 3, now, status="suppressed")
    await _seed(e.store, 3, now, level="info")
    await _seed(e.store, 3, now, key="other:x")  # not a Sentinel request
    e.clock.advance(16)
    await e.s.evaluate()
    assert e.esc.subs[-1]["level"] == "normale"  # second normale this week: under the cap of 2
    await _seed(e.store, 1, now)  # what a real Escalation would have stored
    e.esc.open.clear()
    await set_state(e, "binary_sensor.f", "off", {"device_class": "window"})
    for _ in range(2):
        await e.s.evaluate()  # the occurrence closes, the key re-arms
    await set_state(e, "binary_sensor.f", "on", {"device_class": "window"})
    e.clock.advance(16)
    await e.s.evaluate()
    assert len(e.esc.subs) == 2 and e.esc.subs[-1]["level"] == "info"  # third: notify only


async def test_negative_examples_passed_to_llm(fake_ha, env):
    kitchen(fake_ha)
    e = await env()
    for i in range(12):
        r = parse_request({"title": f"Falso allarme {i}", "context": f"ctx {i} " + "z" * 500, "dedupe_key": KEY},
                          None, 1000.0 + i)
        r.status = "ignored"
        await e.store.add_request(r)
    await _seed(e.store, 1, 2000.0, status="ignored", key="sentinel:door_open_night:cover.g")  # other detector
    await _seed(e.store, 1, 2000.0, status="completed")
    llm = FakeLLM({"confirm": True, "level": "normale", "context": "ok"})
    e.s.triage = Triage(llm, 20)
    e.clock.advance(16)
    await e.s.evaluate()
    [(system, user)] = llm.calls
    assert "Falso allarme 11" in user and "Falso allarme 2" in user and "Falso allarme 1:" not in user
    assert "Falso allarme 0" not in user and "- t: " not in user  # other detector, other status
    assert "z" * 200 not in user  # each negative truncated
    assert e.esc.subs[0]["context"].endswith("] ok")


async def test_store_count_and_recent(tmp_path):
    from hacall.store import Store
    store = await Store.open(tmp_path / "db.sqlite")
    await _seed(store, 2, 100.0)
    await _seed(store, 1, 50.0)
    await _seed(store, 1, 100.0, status="suppressed")
    assert await store.count_requests("sentinel:", "normale", 60.0) == 2
    assert await store.count_requests("sentinel:window", "info", 0.0) == 0
    assert [r.created_at for r in await store.recent_requests("sentinel:", "notified", 2)] == [100.0, 100.0]
    await store.close()


async def test_zero_per_hour_disables_triage():
    llm = FakeLLM({"confirm": False, "level": "info", "context": "x"})
    assert await Triage(llm, 0).review(cand(), {}, []) == cand()  # documented: 0 = everything passes


async def test_triage_waits_for_primary_timeout_plus_fallback(monkeypatch):
    from hacall import rulegen
    from hacall.sentinel import triage
    scale = 0.01  # same ratios as production, milliseconds instead of seconds
    monkeypatch.setattr(triage, "TIMEOUT", triage.TIMEOUT * scale)
    # primary model times out, the fallback answers 5 s later
    llm = FakeLLM({"confirm": False, "level": "info", "context": "x"},
                  delay=(rulegen.GEMINI_PRIMARY_TIMEOUT + 5) * scale)
    assert await Triage(llm, 20).review(cand(), {}, []) is None  # triaged, not failed open


async def test_triage_sees_managing_automations(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("automation.eco", "on", {"friendly_name": "Termostati eco fuori casa"})
    fake_ha.related = {"climate.c": {"automation": ["automation.eco"], "entity": ["climate.c"]}}
    e = await env()
    llm = FakeLLM({"confirm": False, "level": "info", "context": "x"})
    e.s.triage = Triage(llm, 20)
    e.clock.advance(16)
    await e.s.evaluate()
    [(system, user)] = llm.calls
    assert "Automazioni che gestiscono climate.c: Termostati eco fuori casa" in user
    assert "automazione" in system.lower() and e.esc.subs == []
    await e.s.evaluate()
    assert sorted(fake_ha.related_calls) == ["binary_sensor.f", "climate.c"]  # cached


async def test_related_error_does_not_break_triage(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.fail_type = "search/related"
    e = await env()
    llm = FakeLLM({"confirm": True, "level": "normale", "context": "ok"})
    e.s.triage = Triage(llm, 20)
    e.clock.advance(16)
    await e.s.evaluate()
    [(system, user)] = llm.calls
    assert "Automazioni che gestiscono" not in user
    assert e.esc.subs[0]["context"].endswith("] ok")


async def test_related_error_cached_until_refresh(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.fail_type = "search/related"
    e = await env()
    assert await e.s._automations(["binary_sensor.f", "climate.c"]) == {}
    assert await e.s._automations(["binary_sensor.f", "climate.c"]) == {}
    assert len(fake_ha.related_calls) == 1  # the failed one is not retried on every triage
    await e.s._refresh()
    await e.s._automations(["binary_sensor.f", "climate.c"])
    assert len(fake_ha.related_calls) == 3


async def test_related_lookups_run_concurrently(fake_ha, env, monkeypatch):
    kitchen(fake_ha)
    e = await env()
    live = peak = 0

    async def command(msg):
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        await asyncio.sleep(0.02)
        live -= 1
        return {}
    monkeypatch.setattr(e.ha, "command", command)
    await e.s._automations(["binary_sensor.f", "climate.c"])
    assert peak == 2


async def test_own_rules_not_shown_as_managers(fake_ha, env):
    kitchen(fake_ha)
    fake_ha.add_state("automation.eco", "on", {"friendly_name": "Termostati eco fuori casa"})
    fake_ha.add_state("automation.regola", "on", {"friendly_name": "Avvisami se il clima è acceso"})
    fake_ha.labels = [{"label_id": "ha_voice_call", "name": "ha_voice_call"}]
    fake_ha.entity_registry.append({"entity_id": "automation.regola", "labels": ["ha_voice_call"]})
    fake_ha.related = {"climate.c": {"automation": ["automation.eco", "automation.regola"]},
                       "binary_sensor.f": {"automation": ["automation.regola"]}}
    e = await env()
    assert await e.s._automations(["binary_sensor.f", "climate.c"]) == {"climate.c": ["Termostati eco fuori casa"]}
