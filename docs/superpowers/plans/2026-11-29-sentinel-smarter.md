# Sentinel più intelligente (add-on 0.6.1)

Branch `sentinel-smarter`. Field problems reported by Dario on 2026-11-29:
- the dishwasher door (`binary_sensor.lavastoviglie_porta`, device_class `door`) triggers "window/door open with climate";
- away calls report heating that automations already manage;
- in an away call ("luci accese + altri 12") the AI turned the lights off although Dario only asked for information.

Root causes:
- Triage never ran: `sentinel/triage.py` `TIMEOUT = 20` is shorter than `rulegen.GEMINI_PRIMARY_TIMEOUT = 25`, so a slow primary model always hit `TimeoutError` before the fallback model ("passes untriaged" in every log line).
- Detectors only look at device_class and state.
- The call system prompt (`bot.build_system_prompt`) never says to act only on an explicit request.

## Task A (backend): triage timeout
- `sentinel/triage.py`: TIMEOUT must exceed the primary timeout plus a fallback call. Set it to `rulegen.GEMINI_PRIMARY_TIMEOUT + 20` (import the constant; one-line comment why).
- Test: a fake TextLLM that takes longer than 20 s (monkeypatch the timeouts small, keep the ordering) still yields a triaged result, not a fail-open.

## Task B (backend): "Sentinel: ignora" label
- Label name `Sentinel: ignora`. Create it if missing (same pattern as `automations.ensure_label`; generalize that helper to take the name instead of duplicating it).
- `sentinel/registry.py`: keep each entity's `labels` from the entity registry. Detectors and the engine skip any entity carrying the label, both as a subject and as an item (for example a climate in `window_open_climate` or an item in `away_left_on`). If that leaves `away_left_on` with no items, it produces no candidate.
- Routes in `api.py`, with the same device auth as the other `/api/*` routes:
  - `GET /api/sentinel/entities` returns `[{entity_id, name, area, domain, device_class, ignored}]` for every entity any detector can look at (doors, windows, garage doors, safety sensors, climate, lights, garage/gate covers, switches, critical devices). Sort by area, then name.
  - `PUT /api/sentinel/entities/{entity_id}/ignore` with body `{"ignored": bool}` adds or removes the label through `config/entity_registry/update` (keep the other labels). Return 404 for an unknown entity. Update the local registry cache at once, so the next evaluation sees the change.
- Tests: a detector skips a labeled entity; GET lists it with `ignored: true`; PUT adds and removes the label and keeps the other labels; 404.

## Task C (backend): triage knows the automations
- For each candidate entity, find the automations that reference it with HA WS `{"type": "search/related", "item_type": "entity", "item_id": ...}` (the `automation` key in the reply). Map them to friendly names from the state cache. Cache the results for the registry refresh period. On error, send nothing (triage still runs).
- Add them to the triage user message ("Automazioni che gestiscono X: ..."). Add to the triage SYSTEM prompt: if an automation already manages the problem (for example it lowers the thermostats when nobody is home), discard the case or lower it to `info`.
- Tests: the message contains the automation names; an error in search/related does not break triage.

## Task D (backend): no unrequested actions in calls
- `bot.build_system_prompt` instructions: run actions only when Dario explicitly asks for them; when he asks for information, answer without acting; you may propose an action and wait for his yes. Italian text.
- Test that asserts the rule is in the prompt.

## Task E (android): "Entità ignorate dal Sentinel" screen
- Entry point: from the Settings screen, row "Sentinel: entità ignorate".
- Screen: a search field, then the list from `GET /api/sentinel/entities` grouped by area (no area: "Senza stanza"). Each row shows the name, entity_id in small text, and a checkbox "ignora". Tapping it calls PUT, updates optimistically and rolls back with a snackbar on error. Loading and error states. Short Italian help text at the top: "Le entità spuntate non fanno più partire avvisi del Sentinel (ad esempio la porta della lavastoviglie)."
- `network/BackendApi.kt`: two methods following the existing pattern. ViewModel/state following the existing screens (for example `ui/rules`).
- Build: `cd android && ./gradlew.bat testDebugUnitTest assembleDebug`.

## Task F: release
- `backend/config.yaml` version `0.6.1`.
- README Sentinel section (Italian): the label and the app screen; the triage now knows the automations.
- CLAUDE.md Status.
