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


def test_token_filter_redacts_query_tokens():
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0,
                            '%s - "%s %s HTTP/1.1" %d', ("1.2.3.4", "GET", "/ws/call/c1?token=abc.DEF-1&x=2", 101),
                            None)
    assert main.RedactTokens().filter(rec) is True
    assert rec.getMessage() == '1.2.3.4 - "GET /ws/call/c1?token=***&x=2 HTTP/1.1" 101'
    rec = logging.LogRecord("uvicorn.error", logging.INFO, "", 0, "WebSocket /ws?token=secret [accepted]", None, None)
    main.RedactTokens().filter(rec)
    assert rec.getMessage() == "WebSocket /ws?token=*** [accepted]"


def test_token_filter_installed_on_uvicorn_loggers():
    for name in ("uvicorn.error", "uvicorn.access"):
        assert any(isinstance(f, main.RedactTokens) for f in logging.getLogger(name).filters)
