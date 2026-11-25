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


from hacall.settings import VoiceProfile, profile_problems  # noqa: E402

GEMINI = {"name": "gemini", "type": "gemini_live", "voice": "Puck"}


def test_gemini_default_profile(tmp_path):
    s = load_settings(write_options(tmp_path, voice_profiles=[GEMINI], default_voice_profile="gemini",
                                    google_api_key="g"), {})
    p = get_profile(s, None)
    assert (p.type, p.voice, p.model, p.language) == ("gemini_live", "Puck", None, "it")
    assert profile_problems(s, p) == []


def test_profile_missing_key_marked_unavailable(tmp_path):
    s = load_settings(write_options(tmp_path, voice_profiles=[GEMINI], default_voice_profile="gemini",
                                    openai_api_key=""), {})
    assert profile_problems(s, get_profile(s, None)) == [
        "google_api_key mancante", "serve google_api_key o openai_api_key per la conferma vocale"]
    s2 = load_settings(write_options(tmp_path, openai_api_key=""), {})
    assert profile_problems(s2, get_profile(s2, None)) == ["openai_api_key mancante"]


def test_cascaded_requires_all_components(tmp_path):
    s = load_settings(write_options(tmp_path, voice_profiles=[{"name": "c", "type": "cascaded"}],
                                    default_voice_profile="c"), {})
    assert "cascaded richiede stt, llm, tts" in profile_problems(s, get_profile(s, None))
    full = {"name": "c", "type": "cascaded", "stt": "deepgram", "llm": "anthropic", "tts": "elevenlabs"}
    s = load_settings(write_options(tmp_path, voice_profiles=[full], default_voice_profile="c",
                                    openai_api_key="o"), {})
    assert profile_problems(s, get_profile(s, None)) == [
        "deepgram_api_key mancante", "anthropic_api_key mancante", "elevenlabs_api_key mancante",
        "elevenlabs richiede tts_voice"]
    local = {"name": "c", "type": "cascaded", "stt": "openai", "llm": "openai_compatible",
             "llm_base_url": "http://ollama:11434/v1", "tts": "piper"}
    s = load_settings(write_options(tmp_path, voice_profiles=[local], default_voice_profile="c"), {})
    assert profile_problems(s, get_profile(s, None)) == ["piper richiede tts_base_url", "piper richiede tts_voice"]
    local.update(tts_base_url="http://piper:5000", tts_voice="it_IT-paola-medium")
    s = load_settings(write_options(tmp_path, voice_profiles=[local], default_voice_profile="c"), {})
    assert profile_problems(s, get_profile(s, None)) == []
    s = load_settings(write_options(tmp_path, voice_profiles=[{**local, "llm_base_url": None,
                      "tts_base_url": "x"}], default_voice_profile="c", openai_api_key=""), {})
    assert any("llm_base_url" in m for m in profile_problems(s, get_profile(s, None)))


def test_cascaded_google_stt_not_supported(tmp_path):
    # Pipecat's Google STT needs a service account; an AI Studio key cannot drive it.
    with pytest.raises(ValueError):
        VoiceProfile(name="c", type="cascaded", stt="google", llm="google", tts="google")


def test_unknown_type_rejected(tmp_path):
    with pytest.raises(ValueError):
        load_settings(write_options(tmp_path, voice_profiles=[{"name": "p", "type": "nope"}]), {})


def test_existing_openai_options_still_load(tmp_path):
    prof = {"name": "p", "type": "openai_realtime", "model": "gpt-realtime", "voice": "marin"}
    s = load_settings(write_options(tmp_path, voice_profiles=[prof]), {})
    assert (s.google_api_key, s.fallback_voice_profile) == ("", None)
    assert profile_problems(s, s.voice_profiles[0]) == []
    assert VoiceProfile(name="x", type="openai_realtime").model == "gpt-realtime"


def test_fallback_must_exist_if_set(tmp_path):
    with pytest.raises(ValueError):
        load_settings(write_options(tmp_path, fallback_voice_profile="nope"), {})
    assert load_settings(write_options(tmp_path, fallback_voice_profile="p"), {}).fallback_voice_profile == "p"
    assert load_settings(write_options(tmp_path, fallback_voice_profile=""), {}).fallback_voice_profile is None


def test_unavailable_default_loads_and_logs(tmp_path, caplog):
    load_settings(write_options(tmp_path, voice_profiles=[GEMINI], default_voice_profile="gemini"), {})
    assert "gemini" in caplog.text and "google_api_key mancante" in caplog.text


def test_blank_optional_profile_fields_are_none(tmp_path):
    # The add-on UI stores unset options as "": they must mean "use the default".
    blank = {"name": "g", "type": "gemini_live", "model": "", "voice": "", "stt": "", "stt_model": "",
             "llm": "", "llm_model": "", "llm_base_url": "", "llm_api_key": "", "tts": "",
             "tts_voice": "", "tts_base_url": ""}
    s = load_settings(write_options(tmp_path, voice_profiles=[blank, {**PROFILE, "model": "", "voice": ""}],
                                    default_voice_profile="g", google_api_key="k"), {})
    g, o = s.voice_profiles
    assert all(getattr(g, f) is None for f in blank if f not in ("name", "type"))
    assert (o.model, o.voice) == ("gpt-realtime", "marin")


def test_escalation_options_defaults_and_hhmm_validation(tmp_path):
    from hacall.escalation import Timings
    s = load_settings(write_options(tmp_path), {})
    assert (s.quiet_hours_start, s.quiet_hours_end) == ("23:00", "07:30")
    assert Timings.from_settings(s) == Timings(300, 120, 1800)
    with pytest.raises(ValueError, match="HH:MM"):
        load_settings(write_options(tmp_path, quiet_hours_end="25:00"), {})
