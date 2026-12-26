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
    - `reminders.py`: spoken reminders on Echos, speakers and phones (native on a TECHO5 Echo at a time, else an HA automation; `Cleaner` deletes finished one-shot ones), scheduled actions, list and delete;
    - `info.py`: read-only questions (weather, calendar, lists, history, camera description);
    - `ha.py`: the HA WS/REST client;
    - `api.py`: routes and lifespan;
    - `rulegen.py`: turns the app's free-text request into an HA automation (LLM);
    - `sentinel/`: autonomous detection (`registry.py` entity map, `detectors.py`, `engine.py` durations/dedupe/re-arm, `triage.py` LLM filter with hourly budget and weekly cap); it submits requests through `escalation.py`;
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
  - After a PC reboot the phone may show as `unauthorized` or not at all: ask Dario to set USB mode to "Trasferimento file" and accept "Consentire il debug USB?".
  - Launcher icon: adaptive icon in `res/mipmap-*` generated from `icona.jpg` (art in the 72dp safe area, background `#000525`).
- Release:
  1. merge into `master`;
  2. `git push origin master:main`;
  3. in HA, update the add-on (slug `2db85c17_ha_voice_call`). The Hass MCP `ha_manage_app` can run `check_updates` and `update`.
- Add-on logs: Hass MCP `ha_get_logs` with `source=supervisor` and `slug=2db85c17_ha_voice_call`. The `debug: true` option turns on Pipecat DEBUG logs; turn it off afterwards.

## Status (2026-11-26)
- Phases 1–5 are done, released and live (add-on 0.6.0, `main` = `master`). Phase 5 Sentinel passed the live safety-alarm test, including re-alerting after off→on.
- 0.6.1 (Sentinel smarter: triage timeout fix, ignore label + app screen, triage sees automations, call AI acts only on explicit request) is live since 2026-11-29 (app reinstalled). Watch "triage discarded" log lines: triage really runs for the first time.
- Still to test live: rule creation from the app (Phase 4), Sentinel "Non segnalare più", window-open-with-climate, away and door-at-night detectors.
- Phase 6 (optional, last in the spec §9): WebRTC/UDP vs WebSocket latency test on 4G. ON HOLD since 2026-11-26; Dario may restart it the week of 2026-11-30. Don't start it unasked; when asked, write its plan in `docs/superpowers/plans/` first.
- 0.7.0 live since 2026-12-01: optional `links` on call requests (buttons on the incoming-call notification; the doorbell automation uses `app://com.oceanwing.battery.cam`). Eufy Security integration installed; automations/dashboards use the Eufy cameras (`camera.*_*`), while the Hup app keeps the generic ones on purpose.
- 0.8.0 live since 2026-12-01: "Chiama casa" (POST /api/calls/outgoing, app button, home-screen widget, 2 ringback rings, AI picks up). Android Auto (app only, same day): car screen with "Chiama casa" (Car App Library 1.7.0, CALLING category) and calls mirrored to Core-Telecom 1.0.1 only while projecting. Untested in the car; docs say a sideloaded car app may not show on a real car (Play internal track needed). Compose pinned to 1.6.6 via lifecycle 2.8.2.
- 0.8.1 released 2026-12-22: Sentinel calls may turn off the reported climates; ACs (`cool` in `hvac_modes`) told apart from radiators, which are ignored while `input_select.stato_clima` is "Freddo" (ACs heat the house). `allowed_services` is broad at Dario's request, so openers (`ALWAYS_CRITICAL` in `tools.py`: lock, alarm, buttons, gate and garage switches) always need the spoken confirmation; add any new opener there. Never allow `automation.trigger` or `input_text.*` (they bypass the gate / hold the alarm code). To test live: turning off an AC in a call.
- 0.9.0 released 2026-12-26: spoken reminders on Echos, speakers, phones or as a call; scheduled actions; list/delete; weather, calendar, shopping list, history, landing camera (picture goes to Google through `ai_task`). The call AI sees the entities exposed to Assist plus the HA label "Chiamata: visibile"; never put lock or alarm in Assist for this. `automation` is in `ALWAYS_CRITICAL`. To test live: all of it by voice, and an announcement on a Google Home.
- Car button (app only, branch `car-media-button`, 2026-12-26): Android Auto hides sideloaded Car App Library apps even with "Unknown sources", so `CallHomeMediaService` exposes "Chiama casa" as a media app. Only taps may place or end a call: never handle `onPlay`/`onPause` there (Android Auto autoplays on connect). To test in the car: icon, call, microphone, car speakers.
- Weekly cap effectively off: add-on option `sentinel_max_calls_per_week` set to 1000 on 2026-11-29 at Dario's request (`0` would make every normal alert info-only).
- Open follow-ups and accepted rulings: `docs/superpowers/plans/followups.md`.
- Dropped on 2026-11-26: publishing an English, de-personalized fork (too much effort; Firebase setup per user is the hard part).
- Production steps (push to `main`, add-on update) need Dario's explicit OK.

## Rules
- Never commit `google-services.json`, the Firebase service account, or API keys.
  - Keys live only in the add-on options. They are never sent to the app or logged.
- Critical actions (`critical_domains`) need a spoken confirmation. That confirmation must fail closed, and `parse_confirmation_intent` stays strict.
- Implementation work goes through a team of agents (subagent-driven-development): one branch per phase, a review for each task, then a final review.
- Docs and UI text are in Italian; code and comments are in English.
