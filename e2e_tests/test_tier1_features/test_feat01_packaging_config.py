"""Feature 1: HA Add-on Packaging & Configuration (T1-PKG) Test Cases."""
from pathlib import Path
import pytest
import yaml
import httpx

STAGED_BACKEND = Path(r"C:\Users\Dario\.gemini\antigravity-cli\scratch\teamwork_tmp\d721ea44-7318-4c51-aa38-c6f38797bd0e\backend")
WORKSPACE_BACKEND = Path(r"C:\Progetti\Call\backend")


def _get_config_yaml_content() -> str:
    candidates = [WORKSPACE_BACKEND / "config.yaml", Path("backend/config.yaml"), STAGED_BACKEND / "config.yaml"]
    for p in candidates:
        if p.exists():
            return p.read_text(encoding="utf-8")
    pytest.fail("backend/config.yaml not found on disk")


def _get_dockerfile_content() -> str:
    candidates = [WORKSPACE_BACKEND / "Dockerfile", Path("backend/Dockerfile"), STAGED_BACKEND / "Dockerfile"]
    for p in candidates:
        if p.exists():
            return p.read_text(encoding="utf-8")
    pytest.fail("backend/Dockerfile not found on disk")


def _get_run_sh_content() -> str:
    candidates = [WORKSPACE_BACKEND / "run.sh", Path("backend/run.sh"), STAGED_BACKEND / "run.sh"]
    for p in candidates:
        if p.exists():
            return p.read_text(encoding="utf-8")
    pytest.fail("backend/run.sh not found on disk")


@pytest.mark.tier1
def test_config_yaml_schema_and_manifest():
    """E2E-T1-PKG-01: Valid config.yaml Schema and Supervisor Manifest."""
    raw_content = _get_config_yaml_content()
    data = yaml.safe_load(raw_content)

    assert data["name"] == "HA Voice Call"
    assert data["slug"] == "ha_voice_call"
    assert "8000/tcp" in data["ports"]
    assert data["ports"]["8000/tcp"] == 8000
    assert "options" in data
    assert data["options"]["ha_url"] == "http://supervisor/core"
    assert data["options"]["audio_sample_rate"] == 16000
    assert "aarch64" in data["arch"]
    assert "amd64" in data["arch"]


@pytest.mark.tier1
def test_dockerfile_packaging_spec():
    """E2E-T1-PKG-02: Dockerfile Packaging and Dependency Specification."""
    content = _get_dockerfile_content()
    assert "3.12" in content, "Dockerfile must use Python 3.12 base image"
    assert "EXPOSE 8000" in content, "Dockerfile must expose port 8000"
    assert "requirements.txt" in content, "Dockerfile must install requirements.txt"
    assert "/run.sh" in content, "Dockerfile must execute /run.sh"


@pytest.mark.tier1
def test_run_sh_bashio_and_standalone_env():
    """E2E-T1-PKG-03: Startup Script run.sh Environment Resolution."""
    content = _get_run_sh_content()
    assert "#!/usr/bin/env bash" in content or "#!/usr/bin/with-contenv" in content
    assert "set -e" in content
    assert "uvicorn" in content
    assert "8000" in content


@pytest.mark.tier1
async def test_addon_config_loader_defaults(rest_client: httpx.AsyncClient):
    """E2E-T1-PKG-04: Add-on Configuration Loader Default Settings."""
    resp = await rest_client.get("/api/config")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ha_url"] == "http://supervisor/core"
    assert data["audio_sample_rate"] == 16000
    assert data["is_mock_mode"] is True


@pytest.mark.tier1
async def test_dynamic_config_update_rest_api(rest_client: httpx.AsyncClient):
    """E2E-T1-PKG-05: Dynamic Configuration Update via REST API."""
    update_payload = {"default_ai_provider": "openai", "audio_sample_rate": 16000}
    put_resp = await rest_client.put("/api/config", json=update_payload)
    assert put_resp.status_code == 200
    updated_data = put_resp.json()
    assert updated_data["default_ai_provider"] == "openai"

    get_resp = await rest_client.get("/api/config")
    assert get_resp.status_code == 200
    assert get_resp.json()["default_ai_provider"] == "openai"
