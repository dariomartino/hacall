#!/bin/sh
# Settings are read from /data/options.json by hacall.settings.load_settings.
exec /app/.venv/bin/uvicorn hacall.main:app --host 0.0.0.0 --port 8000
