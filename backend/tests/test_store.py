import pytest

from hacall.store import CallRecord, Persona, Store


def persona(id="p1", default=False):
    return Persona(id, "Nome", "Ai", "informale", None, default)


def call(call_id="c1", created_at=1.0):
    return CallRecord(call_id, "t", "ctx", "p1", None, "ringing", "h", 100.0, False, created_at, None, None, None)


@pytest.fixture
async def store(tmp_path):
    s = await Store.open(tmp_path / "db.sqlite")
    yield s
    await s.close()


async def test_device_roundtrip(store):
    did = await store.add_device("phone", "kh")
    d = await store.get_device_by_key_hash("kh")
    assert (d.id, d.name, d.key_hash, d.fcm_token) == (did, "phone", "kh", None)
    assert await store.get_device_by_key_hash("zz") is None


async def test_fcm_tokens_unique_and_drop(store):
    a = await store.add_device("a", "ka")
    b = await store.add_device("b", "kb")
    await store.set_fcm_token(a, "t1")
    await store.set_fcm_token(b, "t1")  # token moves to the newest device
    assert await store.fcm_tokens() == ["t1"]
    await store.set_fcm_token(a, "t2")
    assert sorted(await store.fcm_tokens()) == ["t1", "t2"]
    await store.drop_fcm_token("t1")
    assert await store.fcm_tokens() == ["t2"]


async def test_personas_replace_keeps_single_default(store):
    d = await store.add_device("a", "ka")
    await store.replace_personas(d, [persona("p1"), persona("p2", True)])
    assert (await store.default_persona()).id == "p2"
    assert (await store.get_persona("p1")).name == "Nome"
    with pytest.raises(ValueError):
        await store.replace_personas(d, [persona("p1", True), persona("p2", True)])
    assert (await store.default_persona()).id == "p2"  # failed replace left data intact
    await store.replace_personas(d, [persona("p3")])
    assert await store.get_persona("p1") is None


async def test_replace_personas_takes_over_other_device_ids(store):
    a = await store.add_device("a", "ka")
    b = await store.add_device("b", "kb")
    await store.replace_personas(a, [persona("p1", True), persona("pa")])
    await store.replace_personas(b, [Persona("p1", "Nuovo", "Ai", "informale", None, True)])
    assert (await store.default_persona()).name == "Nuovo"
    assert (await store.get_persona("pa")) is not None  # only the colliding ids move


async def test_call_lifecycle_update_and_list_order_desc(store):
    await store.create_call(call("c1", 1.0))
    await store.create_call(call("c2", 2.0))
    await store.update_call("c1", status="active", answered_at=5.0, token_used=True)
    c = await store.get_call("c1")
    assert (c.status, c.answered_at, c.token_used) == ("active", 5.0, True)
    assert [x.call_id for x in await store.list_calls(10, 0)] == ["c2", "c1"]
    assert [x.call_id for x in await store.list_calls(1, 1)] == ["c1"]
    with pytest.raises(ValueError):
        await store.update_call("c1", bogus=1)
    assert await store.get_call("nope") is None


async def test_transcript_and_actions_ordered(store):
    await store.create_call(call())
    await store.add_transcript("c1", "user", "ciao")
    await store.add_transcript("c1", "assistant", "salve")
    await store.add_action("c1", "light.turn_on", "light.x", "ok", "done")
    await store.add_action("c1", "lock.unlock", "lock.y", "denied", "no")
    assert [(t.role, t.text) for t in await store.transcript("c1")] == [("user", "ciao"), ("assistant", "salve")]
    assert [a.service for a in await store.actions("c1")] == ["light.turn_on", "lock.unlock"]


async def test_reopen_persists(tmp_path):
    p = tmp_path / "db.sqlite"
    s = await Store.open(p)
    await s.add_device("a", "ka")
    await s.close()
    s = await Store.open(p)
    assert (await s.get_device_by_key_hash("ka")).name == "a"
    await s.close()


async def test_replace_personas_rolls_back_on_insert_error(store):
    did = await store.add_device("phone", "kh")
    await store.replace_personas(did, [persona("old")])
    with pytest.raises(Exception):
        await store.replace_personas(did, [persona("dup"), persona("dup")])
    assert await store.get_persona("old") is not None
    assert await store.get_persona("dup") is None


async def test_store_v1_db_migrates_to_v2_keeping_calls(tmp_path):
    import aiosqlite

    from hacall.store import SCHEMA
    p = tmp_path / "db.sqlite"
    db = await aiosqlite.connect(p)
    await db.executescript(SCHEMA + "PRAGMA user_version = 1;")
    await db.execute("INSERT INTO calls (call_id, title, context, status, token_used, created_at) "
                     "VALUES ('c1', 't', 'x', 'completed', 0, 1.0)")
    await db.commit()
    await db.close()
    s = await Store.open(p)
    assert (await s.get_call("c1")).title == "t"
    assert await s.open_requests() == []
    await s.close()


async def test_store_request_roundtrip_and_open_requests(store):
    from hacall.requests import parse_request
    r = parse_request({"title": "t", "entities": ["light.x"],
                       "allowed_actions": [{"service": "light.turn_off", "entity_id": "light.x", "auto_ok": True}],
                       "resolved_when": [{"entity_id": "a.b", "state": "on"}]}, "automation.a", 1.0)
    await store.add_request(r)
    assert await store.get_request(r.id) == r
    assert await store.open_requests() == []
    await store.update_request(r.id, status="waiting", outcome="ok")
    got = (await store.open_requests())[0]
    assert got.status == "waiting" and got.outcome == "ok" and got.allowed_actions == r.allowed_actions
    await store.update_request(r.id, status="resolved")
    assert await store.open_requests() == [] and len(await store.list_requests(10, 0)) == 1
    with pytest.raises(ValueError):
        await store.update_request(r.id, bogus="x")
    assert not await store.is_suppressed("k")
    await store.add_suppression("k")
    await store.add_suppression("k")
    assert await store.is_suppressed("k")

async def test_store_v2_db_migrates_to_v3_keeping_requests(tmp_path):
    import aiosqlite

    from hacall.store import SCHEMA, SCHEMA_V2
    p = tmp_path / "db.sqlite"
    db = await aiosqlite.connect(p)
    await db.executescript(SCHEMA + SCHEMA_V2 + "PRAGMA user_version = 2;")
    await db.execute("INSERT INTO requests (id, title, context, level, dedupe_key, created_at, entities, "
                     "allowed_actions, resolved_when, status) VALUES ('r1', 't', '', 'info', 'k', 1.0, '[]', "
                     "'[]', '[]', 'info_sent')")
    await db.commit()
    await db.close()
    s = await Store.open(p)
    assert (await s.get_request("r1")).links == []
    await s.close()


async def test_store_request_links_roundtrip(store):
    from hacall.requests import parse_request
    r = parse_request({"title": "t", "links": [{"title": "Parla", "uri": "app://p"}]}, None, 1.0)
    await store.add_request(r)
    assert await store.get_request(r.id) == r
    r2 = parse_request({"title": "t", "links": [{"title": "B", "uri": "https://b"}]}, None, 1.0)
    await store.update_request(r.id, links=r2.links)
    assert (await store.get_request(r.id)).links == r2.links
