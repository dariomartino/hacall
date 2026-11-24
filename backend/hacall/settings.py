import json
import os
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, model_validator

SUPERVISOR_WS = "ws://supervisor/core/websocket"


class VoiceProfile(BaseModel):
    name: str
    type: Literal["openai_realtime"]
    model: str = "gpt-realtime"
    voice: str = "marin"


class Settings(BaseModel):
    public_url: str = ""  # unused: the app uses its own configured backend URL
    pairing_code: str
    openai_api_key: str
    voice_profiles: list[VoiceProfile]
    default_voice_profile: str
    critical_domains: list[str] = ["lock", "alarm_control_panel", "valve", "cover"]
    readable_domains: list[str] = []
    allowed_services: list[str] = []  # "domain.service"
    ha_url: str
    ha_token: str
    firebase_credentials_path: str = "/config/firebase.json"
    data_dir: Path = Path("/data")

    @model_validator(mode="after")
    def _default_exists(self):
        if self.default_voice_profile not in {p.name for p in self.voice_profiles}:
            raise ValueError(f"default_voice_profile {self.default_voice_profile!r} not in voice_profiles")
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
    return Settings(**opts)


def get_profile(settings: Settings, name: str | None) -> VoiceProfile:
    name = name or settings.default_voice_profile
    for p in settings.voice_profiles:
        if p.name == name:
            return p
    raise KeyError(name)
