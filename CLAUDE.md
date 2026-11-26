# HA Voice Call

The Android app rings like a real phone call, and an AI talks to Dario about Home Assistant. The backend is an HA add-on that streams audio between the app and the voice provider (Pipecat).

## Layout
- `backend/`: the add-on (FastAPI + Pipecat 1.17).
  - `hacall/` modules:
    - `bot.py`: the call pipeline;
    - `voice.py`: voice profiles;
    - `tools.py`: HA tools and the confirmation gate;
    - `calls.py`: the call lifecycle;
    - `escalation.py`: notify-then-call;
    - `requests.py`: parses `ha_voice_call_request`;
    - `automations.py`: HA automation config and labels;
    - `ha.py`: the HA WS/REST client;
    - `api.py`: routes and lifespan;
    - `store.py`: SQLite.
  - `config.yaml`: add-on options and the version. Bump the version on every release, because HA updates only on a version change.
- `android/`: Kotlin/Compose app.
  - `service/`: FCM, Telecom, notifications.
  - `network/BackendApi.kt`: the REST client.
  - `ui/`: the screens.
- `docs/superpowers/specs/` holds the design. `docs/superpowers/plans/` holds one plan per phase plus `followups.md`.
- `.superpowers/sdd/<plan>/progress.md` is the local ledger of the phase in progress. Resume from it and from `git log`.

## Commands
- Backend tests: `cd backend && uv run -p 3.12 pytest -q`. Python 3.12 via uv is required; the system Python 3.15 breaks pipecat.
- Android: `cd android && ./gradlew.bat testDebugUnitTest assembleDebug`.
- Install on the phone: `"$LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe" install -r android/app/build/outputs/apk/debug/app-debug.apk`.
  - HyperOS blocks `input` and `settings put` over adb.
- Release:
  1. merge into `master`;
  2. `git push origin master:main`;
  3. in HA, update the add-on (slug `2db85c17_ha_voice_call`). The Hass MCP `ha_manage_app` can run `check_updates` and `update`.
- Add-on logs: Hass MCP `ha_get_logs` with `source=supervisor` and `slug=2db85c17_ha_voice_call`. The `debug: true` option turns on Pipecat DEBUG logs; turn it off afterwards.

## Rules
- Never commit `google-services.json`, the Firebase service account, or API keys.
  - Keys live only in the add-on options. They are never sent to the app or logged.
- Critical actions (`critical_domains`) need a spoken confirmation. That confirmation must fail closed, and `parse_confirmation_intent` stays strict.
- Implementation work goes through a team of agents (subagent-driven-development): one branch per phase, a review for each task, then a final review.
- Docs and UI text are in Italian; code and comments are in English.
