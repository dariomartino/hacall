import json

import pytest

from hacall.settings import get_profile, load_settings

PROFILE = {"name": "p", "type": "openai_realtime"}


def write_options(tmp_path, **over):
    opts = {
        "public_url": "https://x",
        "pairing_code": "",
        "openai_api_key": "k",
        "voice_profiles": [PROFILE],
        "default_voice_profile": "p",
        "ha_url": "",
        "ha_token": "",
        "data_dir": str(tmp_path),
        **over,
    }
    path = tmp_path / "options.json"
    path.write_text(json.dumps(opts))
    return path


def test_loads_options_json(tmp_path):
    s = load_settings(write_options(tmp_path), {"SUPERVISOR_TOKEN": "x"})
    assert s.voice_profiles[0].voice == "marin"
    assert s.ha_url == "ws://supervisor/core/websocket"
    assert s.ha_token == "x"


def test_env_overrides_for_dev(tmp_path):
    s = load_settings(write_options(tmp_path), {"HA_URL": "ws://h", "HA_TOKEN": "t"})
    assert (s.ha_url, s.ha_token) == ("ws://h", "t")


def test_pairing_code_generated_and_persisted(tmp_path):
    path = write_options(tmp_path)
    code = load_settings(path, {}).pairing_code
    assert len(code) == 8 and code.isdigit()
    assert (tmp_path / "pairing_code").read_text() == code
    assert load_settings(path, {}).pairing_code == code


def test_default_profile_must_exist(tmp_path):
    with pytest.raises(ValueError):
        load_settings(write_options(tmp_path, default_voice_profile="nope"), {})


def test_critical_domains_default(tmp_path):
    s = load_settings(write_options(tmp_path), {})
    assert s.critical_domains == ["lock", "alarm_control_panel", "valve", "cover"]


def test_get_profile(tmp_path):
    s = load_settings(write_options(tmp_path), {})
    assert get_profile(s, None).name == "p"
    with pytest.raises(KeyError):
        get_profile(s, "zzz")


def test_empty_pairing_file_regenerated(tmp_path):
    (tmp_path / "pairing_code").write_text("  \n")
    code = load_settings(write_options(tmp_path), {}).pairing_code
    assert len(code) == 8 and code.isdigit()
    assert (tmp_path / "pairing_code").read_text() == code


def test_public_url_optional(tmp_path):
    path = write_options(tmp_path)
    opts = json.loads(path.read_text())
    del opts["public_url"]
    path.write_text(json.dumps(opts))
    assert load_settings(path, {"SUPERVISOR_TOKEN": "x"}).public_url == ""
