"""Unit tests for configuration loading and validation."""

import os
from pathlib import Path
import pytest
from src.config import AddonConfig, load_config


def test_default_config_values(monkeypatch, tmp_path: Path):
    """Test default configuration when options.json is absent and no env vars are set."""
    # Ensure env vars are clean
    for key in ["HA_URL", "HA_TOKEN", "SUPERVISOR_TOKEN", "DEFAULT_AI_PROVIDER", "MOCK_MODE"]:
        monkeypatch.delenv(key, raising=False)

    non_existent = tmp_path / "does_not_exist.json"
    cfg = load_config(non_existent)

    assert cfg.ha_url == "http://supervisor/core"
    assert cfg.ha_token is None
    assert cfg.effective_ha_token == ""
    assert cfg.default_ai_provider == "gemini"
    assert cfg.audio_sample_rate == 16000
    assert cfg.log_level == "info"
    assert cfg.is_mock_mode is False


def test_load_config_from_options_file(temp_options_file, monkeypatch):
    """Test loading configuration from options.json."""
    for key in ["HA_URL", "HA_TOKEN", "SUPERVISOR_TOKEN", "DEFAULT_AI_PROVIDER", "MOCK_MODE"]:
        monkeypatch.delenv(key, raising=False)
    options_data = {
        "ha_url": "http://192.168.1.50:8123",
        "ha_token": "token_from_options",
        "default_ai_provider": "openai",
        "audio_sample_rate": 24000,
        "log_level": "debug",
    }
    options_path = temp_options_file(options_data)
    cfg = load_config(options_path)

    assert cfg.ha_url == "http://192.168.1.50:8123"
    assert cfg.ha_token == "token_from_options"
    assert cfg.effective_ha_token == "token_from_options"
    assert cfg.default_ai_provider == "openai"
    assert cfg.audio_sample_rate == 24000
    assert cfg.log_level == "debug"


def test_env_var_overrides_options_file(temp_options_file, monkeypatch):
    """Test that environment variables take precedence over options.json."""
    options_data = {
        "ha_url": "http://192.168.1.50:8123",
        "ha_token": "options_token",
        "default_ai_provider": "gemini",
    }
    options_path = temp_options_file(options_data)

    monkeypatch.setenv("HA_URL", "http://override-ha:8123")
    monkeypatch.setenv("HA_TOKEN", "override_token")
    monkeypatch.setenv("DEFAULT_AI_PROVIDER", "claude")

    cfg = load_config(options_path)

    assert cfg.ha_url == "http://override-ha:8123"
    assert cfg.ha_token == "override_token"
    assert cfg.default_ai_provider == "claude"


def test_effective_ha_token_priority(temp_options_file, monkeypatch):
    """Test effective_ha_token resolution logic."""
    # 1. Neither set
    monkeypatch.delenv("HA_TOKEN", raising=False)
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    cfg = AddonConfig()
    assert cfg.effective_ha_token == ""

    # 2. Only supervisor_token
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup_tok_123")
    cfg = load_config(temp_options_file({}))
    assert cfg.effective_ha_token == "sup_tok_123"

    # 3. Both set: ha_token takes precedence
    monkeypatch.setenv("HA_TOKEN", "user_tok_456")
    cfg = load_config(temp_options_file({}))
    assert cfg.effective_ha_token == "user_tok_456"


def test_corrupt_options_file_graceful_fallback(tmp_path: Path):
    """Test that malformed JSON in options.json does not crash the loader."""
    bad_file = tmp_path / "corrupt_options.json"
    bad_file.write_text("{ unclosed json: ", encoding="utf-8")

    cfg = load_config(bad_file)
    assert cfg.ha_url == "http://supervisor/core"
    assert cfg.audio_sample_rate == 16000


def test_sample_rate_fallback_on_invalid_int(temp_options_file):
    """Test that non-numeric audio_sample_rate falls back safely to 16000."""
    options_data = {"audio_sample_rate": "not-an-integer"}
    options_path = temp_options_file(options_data)

    cfg = load_config(options_path)
    assert cfg.audio_sample_rate == 16000


def test_mock_mode_flag_via_env(temp_options_file, monkeypatch):
    """Test mock mode activation via MOCK_MODE environment variable."""
    monkeypatch.setenv("MOCK_MODE", "true")
    cfg = load_config(temp_options_file({}))
    assert cfg.is_mock_mode is True

    monkeypatch.setenv("MOCK_MODE", "0")
    cfg = load_config(temp_options_file({}))
    assert cfg.is_mock_mode is False
