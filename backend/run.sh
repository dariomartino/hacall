#!/usr/bin/env bash
set -e

# Detect if running under Home Assistant bashio
if type bashio::log.info &>/dev/null; then
    bashio::log.info "Starting HA Voice Call Add-on under Supervisor..."
    export HA_URL="$(bashio::config 'ha_url')"
    export HA_TOKEN="$(bashio::config 'ha_token')"
    export DEFAULT_AI_PROVIDER="$(bashio::config 'default_ai_provider')"
    export GEMINI_API_KEY="$(bashio::config 'gemini_api_key')"
    export OPENAI_API_KEY="$(bashio::config 'openai_api_key')"
    export ANTHROPIC_API_KEY="$(bashio::config 'anthropic_api_key')"
    export LOCAL_MODEL_URL="$(bashio::config 'local_model_url')"
    export AUDIO_SAMPLE_RATE="$(bashio::config 'audio_sample_rate')"
    export LOG_LEVEL="$(bashio::config 'log_level')"
else
    echo "[INFO] Starting HA Voice Call Add-on in standalone environment..."
    export LOG_LEVEL="${LOG_LEVEL:-info}"
fi

exec uvicorn src.main:app --host 0.0.0.0 --port 8000 --log-level "${LOG_LEVEL,,}"
