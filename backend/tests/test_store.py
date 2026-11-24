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
