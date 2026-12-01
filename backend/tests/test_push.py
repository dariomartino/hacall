import asyncio

import pytest
from firebase_admin import messaging

from hacall import push
from hacall.push import FirebasePusher, incoming_call_payload


def test_payload_all_strings_and_keys():
    p = incoming_call_payload("c1", "tok", "Ciao", "p1", 2, 1234)
    assert set(p) == {"type", "call_id", "call_token", "title", "persona_id", "level", "ts"}
    assert p["type"] == "incoming_call"
    assert all(isinstance(v, str) for v in p.values())
    assert p["level"] == "2" and p["ts"] == "1234"


def test_payloads_carry_links_as_json():
    import json

    from hacall.push import alert_payload
    from hacall.requests import parse_request
    r = parse_request({"title": "t", "links": [{"title": "Parla", "uri": "app://p"}]}, None, 1.0)
    assert json.loads(alert_payload(r, False)["links"]) == [{"title": "Parla", "uri": "app://p"}]
    assert "links" not in alert_payload(parse_request({"title": "t"}, None, 1.0), False)
    p = incoming_call_payload("c1", "tok", "Ciao", "p1", 2, 1234, r.links)
    assert json.loads(p["links"]) == [{"title": "Parla", "uri": "app://p"}]


def _pusher(monkeypatch):
    monkeypatch.setattr(push.firebase_admin, "initialize_app", lambda cred, name=None: object())
    monkeypatch.setattr(push.credentials, "Certificate", lambda path: object())
    monkeypatch.setattr(push.os.path, "isfile", lambda p: True)
    return FirebasePusher("creds.json")


def test_firebase_pusher_reports_unregistered(monkeypatch):
    fp = _pusher(monkeypatch)
    seen = []

    def fake_send(msg, app=None):
        tok = msg.token
        seen.append(msg)
        if tok == "bad":
            raise messaging.UnregisteredError("x", None, None)
        if tok == "mismatch":
            raise messaging.SenderIdMismatchError("x", None, None)
        if tok == "boom":
            raise RuntimeError("net")
        return "id"

    monkeypatch.setattr(messaging, "send", fake_send)
    out = asyncio.run(fp.send_incoming_call(["ok", "bad", "mismatch", "boom"], {"type": "incoming_call"}))
    assert out == ["bad", "mismatch"]
    assert len(seen) == 4
    assert seen[0].data == {"type": "incoming_call"}
    assert seen[0].android.priority == "high" and seen[0].android.ttl == 60
    assert seen[0].notification is None


def test_missing_credentials_file():
    with pytest.raises(FileNotFoundError):
        FirebasePusher("nope.json")


def test_send_data_reports_invalid_tokens(monkeypatch):
    fp = _pusher(monkeypatch)

    def fake_send(msg, app=None):
        if msg.token == "bad":
            raise messaging.UnregisteredError("x", None, None)
        return "id"

    monkeypatch.setattr(messaging, "send", fake_send)
    assert asyncio.run(fp.send_data(["ok", "bad"], {"type": "alert"})) == ["bad"]


def test_alert_ttl_is_a_day_call_ttl_a_minute(monkeypatch):
    fp = _pusher(monkeypatch)
    seen = []
    monkeypatch.setattr(messaging, "send", lambda msg, app=None: seen.append(msg.android.ttl))
    asyncio.run(fp.send_data(["ok"], {"type": "alert"}))
    asyncio.run(fp.send_incoming_call(["ok"], {"type": "incoming_call"}))
    assert seen == [86400, 60]
