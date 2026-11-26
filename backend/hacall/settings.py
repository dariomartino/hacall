import json
import logging
import os
import secrets
from datetime import datetime
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

log = logging.getLogger(__name__)
SUPERVISOR_WS = "ws://supervisor/core/websocket"


class VoiceProfile(BaseModel):
    name: str
    type: Literal["openai_realtime", "gemini_live", "cascaded"]
    model: str | None = None
    voice: str | None = None
    stt: Literal["deepgram", "openai"] | None = None  # Pipecat's Google STT needs a service account
    stt_model: str | None = None
    llm: Literal["openai_compatible", "anthropic", "google"] | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    tts: Literal["elevenlabs", "openai", "google", "piper"] | None = None
    tts_voice: str | None = None
    tts_base_url: str | None = None  # Piper HTTP
    language: str = "it"

    @field_validator("model", "voice", "stt", "stt_model", "llm", "llm_model", "llm_base_url",
                     "llm_api_key", "tts", "tts_voice", "tts_base_url", mode="before")
    @classmethod
    def _blank_is_none(cls, v):  # add-on UI stores an unset option as ""
        return v or None

    @model_validator(mode="after")
    def _openai_defaults(self):  # options.json written before multi-provider omit these
        if self.type == "openai_realtime":
            self.model = self.model or "gpt-realtime"
            self.voice = self.voice or "marin"
        return self


class Settings(BaseModel):
    public_url: str = ""  # unused: the app uses its own configured backend URL
    pairing_code: str
    openai_api_key: str = ""
    google_api_key: str = ""
    anthropic_api_key: str = ""
    deepgram_api_key: str = ""
    elevenlabs_api_key: str = ""
    debug: bool = False  # Pipecat DEBUG logs, for diagnosing provider problems
    confirm_model: str = ""  # spoken-confirmation transcriber model; "" = provider default
    rules_model: str = ""  # rule-drafting text LLM model; "" = provider default
    voice_profiles: list[VoiceProfile]
    default_voice_profile: str
    fallback_voice_profile: str | None = None
    critical_domains: list[str] = ["lock", "alarm_control_panel", "valve", "cover"]
    readable_domains: list[str] = []
    allowed_services: list[str] = []  # "domain.service"
    ha_url: str
    ha_token: str
    firebase_credentials_path: str = "/config/firebase.json"
    data_dir: Path = Path("/data")
    quiet_hours_start: str = "23:00"  # local time; the window may cross midnight
    quiet_hours_end: str = "07:30"
    normal_call_delay_min: float = 5
    retry_delay_min: float = 2
    min_call_interval_min: float = 30
    sentinel_enabled: bool = True
    sentinel_disabled_detectors: list[str] = []  # detector ids
    sentinel_window_open_min: int = 15
    sentinel_door_night_min: int = 10
    sentinel_unavailable_min: int = 30
    sentinel_battery_pct: int = 10
    sentinel_high_power_w: int = 200
    sentinel_llm_per_hour: int = 20
    sentinel_max_calls_per_week: int = 2

    @field_validator("quiet_hours_start", "quiet_hours_end")
    @classmethod
    def _hhmm(cls, v):
        try:
            datetime.strptime(v, "%H:%M")
        except ValueError:
            raise ValueError(f"{v!r} is not HH:MM") from None
        return v

    @field_validator("fallback_voice_profile")
    @classmethod
    def _blank_fallback(cls, v):  # add-on UI stores an unset option as ""
        return v or None

    @model_validator(mode="after")
    def _default_exists(self):
        names = {p.name for p in self.voice_profiles}
        for field in ("default_voice_profile", "fallback_voice_profile"):
            v = getattr(self, field)
            if v is not None and v not in names:
                raise ValueError(f"{field} {v!r} not in voice_profiles")
        return self


def load_settings(
    options_path: Path = Path("/data/options.json"),
    env: Mapping[str, str] = os.environ,
) -> Settings:
    opts = json.loads(Path(options_path).read_text())
    if env.get("SUPERVISOR_TOKEN"):
        opts["ha_url"], opts["ha_token"] = SUPERVISOR_WS, env["SUPERVISOR_TOKEN"]
    else:
        opts["ha_url"] = env.get("HA_URL", opts.get("ha_url", ""))
        opts["ha_token"] = env.get("HA_TOKEN", opts.get("ha_token", ""))
    if not opts.get("pairing_code"):
        data_dir = Path(opts.get("data_dir", "/data"))
        f = data_dir / "pairing_code"
        saved = f.read_text().strip() if f.exists() else ""
        if saved:
            opts["pairing_code"] = saved
        else:
            opts["pairing_code"] = "".join(secrets.choice("0123456789") for _ in range(8))
            data_dir.mkdir(parents=True, exist_ok=True)
            f.write_text(opts["pairing_code"])
    settings = Settings(**opts)
    for p in settings.voice_profiles:
        if problems := profile_problems(settings, p):
            msg = "voice profile %r unavailable: %s"
            (log.error if p.name == settings.default_voice_profile else log.warning)(msg, p.name, "; ".join(problems))
    return settings


def get_profile(settings: Settings, name: str | None) -> VoiceProfile:
    name = name or settings.default_voice_profile
    for p in settings.voice_profiles:
        if p.name == name:
            return p
    raise KeyError(name)


_KEY_FIELD = {"deepgram": "deepgram_api_key", "openai": "openai_api_key", "google": "google_api_key",
              "anthropic": "anthropic_api_key", "elevenlabs": "elevenlabs_api_key"}


def profile_problems(settings: Settings, p: VoiceProfile) -> list[str]:
    """Missing keys/fields for a profile; empty list means available."""
    out: list[str] = []

    def need(provider: str):
        f = _KEY_FIELD[provider]
        if not getattr(settings, f) and f"{f} mancante" not in out:
            out.append(f"{f} mancante")

    if p.type == "openai_realtime":
        need("openai")
    elif p.type == "gemini_live":
        need("google")
    elif not (p.stt and p.llm and p.tts):
        out.append("cascaded richiede stt, llm, tts")
    else:
        need(p.stt)
        if p.llm == "openai_compatible":
            if not (p.llm_base_url or settings.openai_api_key):
                out.append("openai_compatible richiede llm_base_url o openai_api_key")
        else:
            need(p.llm)
        if p.tts == "piper":
            if not p.tts_base_url:
                out.append("piper richiede tts_base_url")
        else:
            need(p.tts)
        # No default voice: ElevenLabs has none, and Piper's server rejects "voice": null.
        if p.tts in ("elevenlabs", "piper") and not p.tts_voice:
            out.append(f"{p.tts} richiede tts_voice")
    if p.type != "openai_realtime" and not (settings.google_api_key or settings.openai_api_key):
        out.append("serve google_api_key o openai_api_key per la conferma vocale")
    return out
