import pytest

from hacall import auth
from hacall.auth import consume_call_token, device_from_header, hash_secret, new_call_token, pair
from hacall.settings import Settings, VoiceProfile
from hacall.store import CallRecord, Store


@pytest.fixture(autouse=True)
def _reset_limiter():
    auth._failures.clear()


@pytest.fixture
async def store(tmp_path):
    s = await Store.open(tmp_path / "db.sqlite")
    yield s
    await s.close()


@pytest.fixture
def settings():
    return Settings(public_url="u", pairing_code="1234", openai_api_key="k",
                    voice_profiles=[VoiceProfile(name="a", type="openai_realtime")],
                    default_voice_profile="a", ha_url="h", ha_token="t")


async def test_pair_wrong_code_rejected(store, settings):
    with pytest.raises(PermissionError):
        await pair(store, settings, "0000", "phone")


async def test_pair_rate_limited_after_5(store, settings):
    t = [0.0]
    for _ in range(5):
        with pytest.raises(PermissionError, match="invalid_code"):
            await pair(store, settings, "0000", "p", now=lambda: t[0])
    with pytest.raises(PermissionError, match="too_many_attempts"):
        await pair(store, settings, "1234", "p", now=lambda: t[0])
    t[0] = 601.0
    assert await pair(store, settings, "1234", "p", now=lambda: t[0])


async def test_device_from_header_ok_and_bad(store, settings):
    key = await pair(store, settings, "1234", "phone")
    assert (await device_from_header(store, f"Bearer {key}")).name == "phone"
    for bad in (None, "", "Bearer nope", key, "Basic " + key):
        with pytest.raises(PermissionError):
            await device_from_header(store, bad)


async def _call(store, exp=100.0):
    tok, h = new_call_token()
    await store.create_call(CallRecord("c1", "t", "x", None, None, "ringing", h, exp, False, 1.0, None, None, None))
    return tok


async def test_call_token_single_use(store):
    tok = await _call(store)
    assert (await consume_call_token(store, "c1", tok, 50.0)).call_id == "c1"
    assert (await store.get_call("c1")).token_used
    with pytest.raises(PermissionError):
        await consume_call_token(store, "c1", tok, 50.0)


async def test_call_token_expired(store):
    tok = await _call(store)
    with pytest.raises(PermissionError):
        await consume_call_token(store, "c1", tok, 101.0)


async def test_call_token_wrong_call(store):
    tok = await _call(store)
    with pytest.raises(PermissionError):
        await consume_call_token(store, "nope", tok, 50.0)
    with pytest.raises(PermissionError):
        await consume_call_token(store, "c1", "bad", 50.0)


async def test_call_token_concurrent_consume_single_success(store):
    import asyncio
    tok = await _call(store)
    res = await asyncio.gather(*(consume_call_token(store, "c1", tok, 50.0) for _ in range(2)),
                               return_exceptions=True)
    assert sum(isinstance(r, PermissionError) for r in res) == 1
    assert sum(getattr(r, "call_id", None) == "c1" for r in res) == 1
