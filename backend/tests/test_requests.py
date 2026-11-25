import pytest

from hacall.requests import parse_request


def test_parse_request_defaults():
    r = parse_request({"title": "Porta aperta"}, None, 5.0)
    assert (r.level, r.entities, r.allowed_actions, r.resolved_when) == ("normale", [], [], [])
    assert r.dedupe_key == "Porta aperta" and r.created_at == 5.0 and r.automation_id is None


def test_parse_request_dedupe_defaults_to_automation():
    r = parse_request({"title": "t"}, "automation.porta", 1.0)
    assert r.dedupe_key == "automation.porta" and r.automation_id == "automation.porta"
    assert parse_request({"title": "t", "dedupe_key": "k"}, "automation.porta", 1.0).dedupe_key == "k"


def test_parse_request_rejects_bad_level():
    with pytest.raises(ValueError, match="^level"):
        parse_request({"title": "t", "level": "alta"}, None, 1.0)


def test_parse_request_rejects_target_keys_in_action_data():
    with pytest.raises(ValueError, match="data"):
        parse_request({"title": "t", "allowed_actions": [
            {"service": "light.turn_off", "entity_id": "light.x", "data": {"area_id": "x"}}]}, None, 1.0)


def test_parse_request_caps_lengths():
    with pytest.raises(ValueError, match="^title"):
        parse_request({"title": "x" * 121}, None, 1.0)
    with pytest.raises(ValueError, match="^context"):
        parse_request({"title": "t", "context": "x" * 2001}, None, 1.0)
    with pytest.raises(ValueError, match="^title"):
        parse_request({}, None, 1.0)


def test_parse_request_full():
    r = parse_request({"title": "t", "entities": ["Light.X"], "voice_profile": "v",
                       "allowed_actions": [{"service": "light.turn_off", "entity_id": "light.x", "auto_ok": True}],
                       "resolved_when": [{"entity_id": "binary_sensor.d", "state": "off"}]}, None, 1.0)
    assert r.allowed_actions[0].auto_ok and r.resolved_when[0].state == "off" and r.entities == ["light.x"]


def test_parse_request_rejects_unhashable_level():
    for bad in ([], {}, ["urgente"]):
        with pytest.raises(ValueError, match="^level"):
            parse_request({"title": "t", "level": bad}, None, 1.0)
