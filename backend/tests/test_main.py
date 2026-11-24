import json
import logging

from hacall import main


async def test_build_deps_logs_pairing_code(tmp_path, monkeypatch, caplog):
    opts = tmp_path / "options.json"
    opts.write_text(json.dumps({
        "public_url": "https://x", "pairing_code": "12345678", "openai_api_key": "k",
        "voice_profiles": [{"name": "p", "type": "openai_realtime"}], "default_voice_profile": "p",
        "data_dir": str(tmp_path), "firebase_credentials_path": str(tmp_path / "missing.json"),
    }))
    real = main.load_settings
    monkeypatch.setattr(main, "load_settings", lambda: real(opts, {"HA_URL": "ws://x", "HA_TOKEN": "t"}))
    with caplog.at_level(logging.INFO, logger="hacall.main"):
        deps = await main.build_deps()
    await deps.store.close()
    assert [r.getMessage() for r in caplog.records].count("Codice di associazione app: 12345678") == 1
