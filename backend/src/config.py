"""Configuration loader for HA Voice Call Add-on."""

import json
import logging
import os
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class AddonConfig(BaseModel):
    """Configuration options for HA Voice Call Add-on."""

    ha_url: str = Field(default="http://supervisor/core")
    ha_token: Optional[str] = Field(default=None)
    supervisor_token: Optional[str] = Field(default=None)
    fcm_server_key: Optional[str] = Field(default=None)
    fcm_credentials_json: Optional[str] = Field(default=None)
    default_ai_provider: str = Field(default="gemini")
    gemini_api_key: Optional[str] = Field(default=None)
    openai_api_key: Optional[str] = Field(default=None)
    anthropic_api_key: Optional[str] = Field(default=None)
    local_model_url: Optional[str] = Field(default="http://localhost:11434")
    audio_sample_rate: int = Field(default=16000)
    log_level: str = Field(default="info")
    is_mock_mode: bool = Field(default=False)

    @property
    def effective_ha_token(self) -> str:
        """Returns explicitly configured ha_token or falls back to supervisor_token."""
        return self.ha_token or self.supervisor_token or ""


def load_config(options_path: Optional[Path] = None) -> AddonConfig:
    """Load configuration from options.json (HA Supervisor) and environment variable overrides."""
    if options_path is None:
        options_path = Path("/data/options.json")

    data = {}
    if options_path.exists():
        try:
            with open(options_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            logger.warning(f"Could not load options file from {options_path}: {e}")

    def get_val(key: str, env_var: str, default=None):
        env_val = os.environ.get(env_var)
        if env_val is not None:
            return env_val
        return data.get(key, default)

    sample_rate_raw = get_val("audio_sample_rate", "AUDIO_SAMPLE_RATE", 16000)
    try:
        sample_rate = int(sample_rate_raw)
    except (ValueError, TypeError):
        sample_rate = 16000

    mock_mode_raw = os.environ.get("MOCK_MODE")
    if mock_mode_raw is not None:
        mock_mode = mock_mode_raw.lower() in ("true", "1", "yes")
    else:
        mock_mode = bool(data.get("is_mock_mode", False))

    return AddonConfig(
        ha_url=get_val("ha_url", "HA_URL", "http://supervisor/core"),
        ha_token=get_val("ha_token", "HA_TOKEN", None),
        supervisor_token=os.environ.get("SUPERVISOR_TOKEN", data.get("supervisor_token")),
        fcm_server_key=get_val("fcm_server_key", "FCM_SERVER_KEY", None),
        fcm_credentials_json=get_val("fcm_credentials_json", "FCM_CREDENTIALS_JSON", None),
        default_ai_provider=get_val("default_ai_provider", "DEFAULT_AI_PROVIDER", "gemini"),
        gemini_api_key=get_val("gemini_api_key", "GEMINI_API_KEY", None),
        openai_api_key=get_val("openai_api_key", "OPENAI_API_KEY", None),
        anthropic_api_key=get_val("anthropic_api_key", "ANTHROPIC_API_KEY", None),
        local_model_url=get_val("local_model_url", "LOCAL_MODEL_URL", "http://localhost:11434"),
        audio_sample_rate=sample_rate,
        log_level=get_val("log_level", "LOG_LEVEL", "info"),
        is_mock_mode=mock_mode,
    )
