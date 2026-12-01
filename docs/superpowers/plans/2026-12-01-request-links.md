# Pulsanti link nelle richieste (add-on 0.7.0)

Branch `request-links`. Dario wants a "Parla" button that opens the Eufy app on the HA Voice Call notifications for the doorbell call.

## Contract
`ha_voice_call_request` gets an optional field `links`: a list of at most 2 `{title, uri}`.
- `title`: non-empty string, max 30 chars (Italian button label, e.g. "🎙️ Parla").
- `uri`: non-empty string, max 500 chars. Allowed forms:
  - `app://<android.package.name>`: launch that app (same convention as the HA companion app);
  - `http://`, `https://`, `intent:` or any other scheme with a `:` (opened with ACTION_VIEW).
- Invalid `links` makes the whole payload invalid, like every other field (WARNING in the add-on log naming the field).
- Same dedupe rule as `context`: a request that updates an open one with the same `dedupe_key` replaces its links.

## Task A (backend)
- `requests.py`: parse and validate `links`; store them with the request (`store.py`, add a column with a migration that keeps old rows).
- Send them to the app in the FCM payload of the alert and of the incoming call (look at `push.py` / `escalation.py` for where the payload is built). Encode as a JSON string field `links`.
- Tests: parsing (valid, too many, too long, missing title/uri), persistence, payload contains links.
- README (Italian): the field in the `event_data` table, with the doorbell example (`app://com.oceanwing.battery.cam`).
- `config.yaml` version `0.7.0`.

## Task B (android)
- Parse `links` from the FCM data (`service/AlertPayload.kt` and the incoming-call payload).
- Add one notification action per link to the alert notification and to the incoming-call notification (after the existing actions; Android shows at most 3 actions, so existing ones keep priority and links fill the remaining slots).
- Tapping a link: `app://pkg` uses `packageManager.getLaunchIntentForPackage(pkg)`; anything else `Intent(ACTION_VIEW, Uri.parse(uri))`. Use `FLAG_ACTIVITY_NEW_TASK`; if nothing can handle it, do nothing (no crash). The tap must not answer or decline the call, and must not change the request state.
- Unit test for parsing and for the uri-to-intent choice.
- `./gradlew.bat testDebugUnitTest assembleDebug` must pass.
