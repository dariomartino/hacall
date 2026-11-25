# Fase 3 — Regole + escalation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dario's HA automations ask for a call by firing `ha_voice_call_request`. The backend escalates by level:
- `info`: notification only.
- `normale`: notification, then a call if unanswered.
- `urgente`: a call right away.

Quiet hours, dedupe, anti-spam and auto-cancel via `resolved_when` all apply. The phone shows the notifications with actions: Chiamami / Ignora / Gestisci tu / Non segnalare più.

**Architecture:**
- `hacall/requests.py` parses and validates the event into a `CallRequest`.
- `hacall/escalation.py` owns the state machine. It uses an injectable clock and seconds-based timings, so tests run fast. It persists every request in SQLite and recovers open ones after a restart.
- `CallService` is the only thing that rings the phone. It reports each call's outcome back to `Escalation` through a callback.
- A request that arrives during a call is injected into the live conversation.
- A request that arrives while the phone is ringing is folded into that call.
- New FCM data types carry notifications. The app answers through a REST endpoint.

**Tech Stack:** Python 3.12, FastAPI, aiosqlite, Pipecat 1.17.0, pytest (`uv run -p 3.12 pytest`); Android Kotlin/Compose, OkHttp, FCM.

**Spec:** `docs/superpowers/specs/2026-11-24-ha-voice-call-design.md` §5.4, §6, §9 phase 3. Earlier rulings: `docs/superpowers/plans/followups.md`.

## Global Constraints

- All Phase 1/2 constraints still hold:
  - WS protocol, fail-closed confirmation, `parse_confirmation_intent` strictness;
  - API keys never sent to the app or logged;
  - one call at a time (`CallService._active`).
- Event: `ha_voice_call_request`, `event_data` fields:
  - `title` (required, str ≤ 120);
  - `context` (str ≤ 2000, default "");
  - `level` ∈ `info|normale|urgente` (default `normale`);
  - `entities` (list[str]);
  - `allowed_actions` (list of `{service, entity_id, data?, auto_ok?}`);
  - `resolved_when` (list of `{entity_id, state}`; ALL must hold to cancel);
  - `voice_profile` (str|null);
  - `dedupe_key` (str, default: the source automation's entity_id, else `title`).
  - Invalid payload ⇒ WARNING log naming the bad field; no notification, no call.
- Levels (§6):
  - `info` ⇒ notification only.
  - `normale` ⇒ notification, then a call after `normal_call_delay_min` (default **5**) if no response.
  - `urgente` ⇒ immediate call + notification.
- Unanswered call (`no_answer`/`rejected`) ⇒ one retry after `retry_delay_min` (default **2**). Then a persistent "Chiamata persa" notification with a "Richiama" button.
- Quiet hours: `quiet_hours_start` "23:00" / `quiet_hours_end` "07:30" (local time, add-on options, window may cross midnight).
  - `normale` does not become a call until the window ends: the call is deferred to the end time.
  - `urgente` always calls.
  - `info` is unaffected.
- Dedupe: same `dedupe_key` with an open escalation ⇒ no new escalation. Update its context and keep the higher level (an `urgente` update of an open `normale` escalates immediately).
- `resolved_when` all true (checked on every `state_changed` and once on arrival) ⇒ the open escalation becomes `resolved`. Effects:
  - its notification is cancelled on the phone;
  - a pending call is not made;
  - a ringing or active call is left alone.
- One call at a time:
  - **Active** call ⇒ the request is injected into the live conversation as a user-role note and marked `merged` into that call.
  - **Ringing** call ⇒ the request is appended to that call's context and scope before answer, and marked `merged`.
  - Several due `normale` requests ⇒ one call collecting all of them.
  - `urgente` ⇒ calls now and absorbs every pending `normale`.
- Anti-spam: at most 1 non-urgent call every `min_call_interval_min` (default **30**). Excess due requests wait and merge into the next allowed call.
- Notification actions:
  - `call` ⇒ call now. Ignores quiet hours, since Dario asked.
  - `ignore` ⇒ status `ignored`.
  - `handle` ("Gestisci tu") ⇒ execute only actions with `auto_ok: true` whose domain is not in `critical_domains` and not in `FORBIDDEN_DOMAINS`. There is no LLM involved. A result notification follows.
  - `suppress` ("Non segnalare più") ⇒ add `dedupe_key` to suppressions. If the source automation is known, also call `automation.turn_off` on it.
  - The app shows a confirm dialog before sending `suppress`.
  - The "Gestisci tu" button appears only if at least one eligible action exists.
- Suppressed `dedupe_key` ⇒ incoming requests are stored as `suppressed` and nothing is sent.
- All new add-on options are optional with the defaults above. Existing installs keep working with no config change.
- Persistence: requests survive add-on restarts. On start, open escalations are rescheduled from their stored timestamps. An escalation that was `calling` when the add-on stopped becomes `missed` and gets the "Chiamata persa" notification.

## Review Focus

1. **Window closed before the 5-minute delay.** A `resolved_when` that becomes true makes `normale` never call, and the phone notification disappears. Test: `test_resolved_before_delay_cancels_call_and_notification` (R2).
2. **Automation that fires repeatedly** (sensor flapping) never gives more than one escalation or one call per `dedupe_key`. Test: `test_same_dedupe_key_updates_open_escalation` (R2).
3. **`normale` at 23:30** must not ring at night; it calls at 07:30 if still open. `urgente` at 23:30 rings now. Tests: `test_normale_in_quiet_hours_deferred_to_end`, `test_urgente_ignores_quiet_hours` (R2).
4. **Add-on restart during a pending escalation** neither loses it nor double-calls. Test: `test_recover_reschedules_open_and_marks_calling_missed` (R2).
5. **"Gestisci tu" on a request whose actions include a critical domain** (`cover`, `lock`) must never run those actions. Test: `test_handle_runs_only_auto_ok_non_critical` (R3).

---

## Task R1: Request parsing, storage, HA event subscription

**Files:**
- Create `backend/hacall/requests.py`.
- Modify:
  - `backend/hacall/tools.py` (`AllowedAction.auto_ok`);
  - `backend/hacall/store.py` (schema v2 + migration);
  - `backend/hacall/ha.py` (event subscription + automation lookup).
- Tests: `backend/tests/test_requests.py`, `backend/tests/test_store.py`, `backend/tests/test_ha.py`; extend `backend/tests/fake_ha.py`.

**Interfaces:**
- `AllowedAction` gains `auto_ok: bool = False`.
- `requests.py`:
  - `Condition(entity_id: str, state: str)`.
  - `CallRequest`:
    - `id: str` (uuid hex);
    - `title`, `context`;
    - `level: Literal["info","normale","urgente"]`;
    - `entities: list[str]`;
    - `allowed_actions: list[AllowedAction]`;
    - `resolved_when: list[Condition]`;
    - `voice_profile: str | None`;
    - `dedupe_key: str`;
    - `automation_id: str | None`;
    - `status: str`;
    - `created_at: float`, `notified_at: float | None`, `call_id: str | None`;
    - `outcome: str | None` (human-readable, Italian).
  - `parse_request(data: dict, automation_id: str | None, now: float) -> CallRequest`. Raises `ValueError("<field>: <why>")`.
  - `LEVEL_RANK = {"info": 0, "normale": 1, "urgente": 2}`.
- Store (SCHEMA_VERSION 2; a v1 DB gets the new tables via `CREATE TABLE`, existing data untouched):
  - tables `requests` (row = CallRequest; lists as JSON) and `suppressions(dedupe_key TEXT PRIMARY KEY, created_at REAL)`;
  - `add_request(r)`, `update_request(id, **fields)`, `get_request(id)`, `open_requests() -> list[CallRequest]` (status in `notified|waiting|calling`), `list_requests(limit, offset)`;
  - `add_suppression(key)`, `is_suppressed(key) -> bool`.
- `HAClient`:
  - `add_event_listener(event_type: str, cb: Callable[[dict, str | None], Awaitable[None]])`. `cb(event_data, context_id)`. It subscribes on every (re)connect, and the existing `state_changed` subscription stays.
  - `add_state_listener(cb: Callable[[str], None])` is called with the entity_id after the cache updates.
  - `automation_for_context(context_id: str | None) -> str | None` returns the `automation.*` entity whose cached state `context.id` equals it.

- [ ] **Step 1: Write failing tests**
  - `test_parse_request_defaults`: only a title ⇒ level `normale`, empty lists, `dedupe_key == title`.
  - `test_parse_request_dedupe_defaults_to_automation`.
  - `test_parse_request_rejects_bad_level` ⇒ `ValueError` message starts `level`.
  - `test_parse_request_rejects_target_keys_in_action_data`, with `data: {area_id: x}`.
  - `test_parse_request_caps_lengths`.
  - `test_store_v1_db_migrates_to_v2_keeping_calls`.
  - `test_store_request_roundtrip_and_open_requests`.
  - `test_ha_event_listener_receives_request_and_context`: `fake_ha.fire(event_type, data, context_id)` reaches the cb, and the cb survives a reconnect.
  - `test_ha_automation_for_context`.
- [ ] **Step 2: Run** `uv run -p 3.12 pytest tests/test_requests.py tests/test_store.py tests/test_ha.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** FakeHA needs a `fire()` helper that sends `{"type":"event","event":{"event_type","data","context":{"id"}}}` to subscribers of that type. Events of other types must not touch the state cache.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(requests): parse ha_voice_call_request, store requests, HA event listeners`.

## Task R2: Escalation engine

**Files:**
- Create `backend/hacall/escalation.py`.
- Modify:
  - `backend/hacall/settings.py`, `backend/config.yaml` (options + schema);
  - `backend/hacall/calls.py`: `start_call` gains `request_ids: list[str] = []`; add the `on_call_end` callback hook, called from `_end` with `(call_id, status, request_ids)`.
- Tests: `backend/tests/test_escalation.py`.

**Interfaces:**
- Settings:
  - `quiet_hours_start: str = "23:00"`, `quiet_hours_end: str = "07:30"`, validated `HH:MM`;
  - `normal_call_delay_min: float = 5`, `retry_delay_min: float = 2`, `min_call_interval_min: float = 30`.
- `Timings(normal_delay: float, retry_delay: float, min_interval: float)` holds seconds. `Timings.from_settings(s)`.
- `Escalation(deps: Deps, calls: CallService, timings: Timings, now: Callable[[], datetime] = datetime.now)`:
  - `async start()`: recovers open requests, registers HA listeners for `ha_voice_call_request` and state changes. `close()`.
  - `async submit(data: dict, context_id: str | None) -> CallRequest | None`: the event entry point.
  - `async respond(request_id: str, action: Literal["call","ignore","handle","suppress"]) -> CallRequest`. Raises `KeyError` if unknown and `ValueError("not_open")` if already closed. Exception: `suppress` is allowed on closed requests.
  - Private helpers: `_on_state(entity_id)` and `_on_call_end(call_id, status, request_ids)`.
- Statuses:
  - open: `notified` (waiting for response or delay), `waiting` (due, held by quiet hours/anti-spam/busy), `calling`;
  - closed: `handled` (call completed), `ignored`, `resolved`, `merged`, `missed`, `suppressed`, `auto_handled`, `info_sent`.
- Pushes go through `deps.pusher.send_data(tokens, payload)`. This task adds `send_data` to `FakePusher`; the real `FirebasePusher.send_data` comes in R3. This task uses `FakePusher` recording payloads, with payload builders from R3's interface:
  - `alert_payload(req, can_handle: bool)`;
  - `alert_cancel_payload(request_id)`;
  - `missed_payload(req)`;
  - `result_payload(req, text)`.
  - To keep R2 self-contained, define these builders in `push.py` in this task. Signatures are as listed; the dict values are all `str`.
- Merged call context: the call title is the first request's title, or `"N segnalazioni"` when there are several. The context lists each request as `- <title>: <context>`. The scope is the union of entities and allowed_actions.

- [ ] **Step 1: Write failing tests** (fake clock, timings 0.05 s, `FakePusher`, a fake `CallService` stand-in that records `start_call` and lets the test end calls):
  - `test_info_sends_notification_only`
  - `test_urgente_calls_immediately_and_notifies`
  - `test_normale_calls_after_delay_if_no_response`
  - `test_response_call_calls_now_even_in_quiet_hours`
  - `test_response_ignore_cancels_pending_call`
  - `test_resolved_before_delay_cancels_call_and_notification`
  - `test_resolved_when_already_true_on_arrival_never_notifies`
  - `test_same_dedupe_key_updates_open_escalation`
  - `test_upgrade_to_urgente_escalates_now`
  - `test_normale_in_quiet_hours_deferred_to_end` (window crossing midnight)
  - `test_urgente_ignores_quiet_hours`
  - `test_no_answer_retries_once_then_missed_notification`
  - `test_two_due_normale_make_one_call`
  - `test_urgente_absorbs_pending_normale`
  - `test_min_interval_holds_second_non_urgent_call`
  - `test_request_during_active_call_is_merged` (calls R4's `CallService.add_to_call`; the fake records it)
  - `test_suppressed_key_stores_suppressed_and_sends_nothing`
  - `test_recover_reschedules_open_and_marks_calling_missed`
  - `test_call_busy_holds_request_as_waiting_until_call_ends`
- [ ] **Step 2: Run** `uv run -p 3.12 pytest tests/test_escalation.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Timers: one `asyncio.Task` per open request, to its next due time.
  - A single `_dispatch()` runs after every change. It picks the due requests, applies quiet hours and min-interval, and starts at most one call, or merges into the active/ringing one.
  - Quiet-hours deferral computes the next window end from `now()`.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(escalation): notify-then-call state machine with quiet hours, dedupe, anti-spam`.

## Task R3: Push payloads, respond API, "Gestisci tu", suppression

**Files:**
- Modify `backend/hacall/push.py` (`send_data`), `backend/hacall/api.py`, `backend/hacall/main.py` (wire `Escalation` into app lifespan next to `CallService`), `backend/hacall/escalation.py` (handle/suppress bodies).
- Tests: `backend/tests/test_api.py`, `backend/tests/test_escalation.py`, `backend/tests/test_push.py`; extend `backend/tests/fake_push.py`.

**Interfaces:**
- `Pusher.send_data(tokens, payload: dict[str, str]) -> list[str]` sends a generic high-priority data message and returns the invalid tokens. `send_incoming_call` stays and delegates to it.
- Payload `type` values:
  - `alert` with `request_id`, `title`, `context` (truncated to 500), `level`, `can_handle` ("1"/"0");
  - `alert_cancel` with `request_id`;
  - `missed` with `request_id`, `title`;
  - `result` with `request_id`, `title`, `text`.
- API (device auth like the other routes):
  - `POST /api/requests/{id}/respond` with body `{"action": "call"|"ignore"|"handle"|"suppress"}` returns `{"status": ...}`. Errors: 404 unknown id; 409 `not_open`; 422 bad action; 503 `push_unavailable` for `call` without a pusher.
  - `GET /api/requests?limit&offset` returns the list with `id, title, context, level, status, outcome, created_at, call_id`, so the history shows why it called.
- Behaviour of the `handle` action:
  - It runs the eligible actions through `deps.ha.call_service` with `{**data, "entity_id": entity_id}`. Eligible means `auto_ok` and not critical/forbidden.
  - Outcome: "Eseguito: …" / "Non riuscito: …".
  - It sends a `result` push and sets status `auto_handled`.
- Behaviour of the `suppress` action: `add_suppression(dedupe_key)`. When `automation_id` is set, it also calls `automation.turn_off` with that entity_id. Status becomes `suppressed`, and the escalation's pending call/notification is cancelled.

- [ ] **Step 1: Write failing tests**
  - `test_handle_runs_only_auto_ok_non_critical`: actions `light.turn_off auto_ok`, `cover.close_cover auto_ok`, `switch.turn_off` (not auto_ok) ⇒ only the light runs.
  - `test_alert_can_handle_flag`
  - `test_suppress_disables_source_automation`
  - `test_respond_api_errors` (404/409/422)
  - `test_requests_list_api`
  - `test_send_data_reports_invalid_tokens`
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(api): request responses, Gestisci tu, suppression, generic data push`.

## Task R4: Requests reaching a ringing or active call

**Files:**
- Modify `backend/hacall/calls.py`, `backend/hacall/bot.py`.
- Tests: `backend/tests/test_bot.py`, plus a calls test in `backend/tests/test_api.py` or a new `backend/tests/test_calls.py`.

**Interfaces:**
- `CallService.add_to_call(call_id: str, request: CallRequest) -> bool`:
  - **Ringing:** extends the stored context, `CallScope.entities` and `allowed_actions`, so `run_call` sees them at answer time.
  - **Active:** forwards to the running bot.
  - Returns False if the call is neither ringing nor active.
- `run_call` registers an injector on its `_Link`/state, which `CallService` reaches by call_id. The injector does `worker.queue_frame(LLMMessagesAppendFrame([{"role": "user", "content": f"(Nuova segnalazione: {title}. {context})"}], run_llm=True))`. The new allowed actions join the live `ToolPolicy` scope.
- An injected note must never count as the user's spoken confirmation. It is not a user turn for `ConfirmationGate`/`TurnAudioRecorder`/OpenAI ledger.

- [ ] **Step 1: Write failing tests**
  - `test_add_to_ringing_call_extends_context_and_scope`
  - `test_add_to_active_call_injects_note_and_extends_policy`, with the fake LLM from `tests/fake_llm.py`.
  - `test_injected_note_never_confirms_pending_action`: a pending critical action plus an injected note containing "sì" ⇒ still unconfirmed.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(calls): merge new requests into ringing or active calls`.

## Task R5: Android notifications with actions

**Files:**
- Modify:
  - `android/app/src/main/java/com/dario/hacall/service/HAFirebaseMessagingService.kt` (dispatch by `type`);
  - `android/app/src/main/java/com/dario/hacall/service/CallNotificationManager.kt` (alert channel + notifications);
  - `android/app/src/main/java/com/dario/hacall/network/BackendApi.kt` (`respond`, `requests`);
  - `android/app/src/main/AndroidManifest.xml`.
- Create:
  - `android/app/src/main/java/com/dario/hacall/service/AlertActionReceiver.kt`;
  - `android/app/src/main/java/com/dario/hacall/ui/alert/SuppressConfirmActivity.kt` (dialog-themed, confirms then sends `suppress`).
- Tests: `android/app/src/test/...` unit tests for payload parsing.

**Interfaces:**
- `parseAlert(data: Map<String,String>) -> Alert?` with `requestId, title, context, level, canHandle`. Unknown/missing fields ⇒ null.
- Notification per request (id derived from `request_id`).
  - Channel `alerts`: high importance for `urgente`/`normale`, default for `info`.
  - Buttons: "Chiamami", "Ignora", "Gestisci tu" (only if `canHandle`), "Non segnalare più" (opens `SuppressConfirmActivity`).
- `alert_cancel` removes the notification. `missed` posts a persistent notification with "Richiama" (= `call`). `result` posts a plain notification with `text`.
- `AlertActionReceiver` calls `BackendApi.respond(requestId, action)` off the main thread with `goAsync()`. It removes the notification on success. On failure it shows a "Non riuscito, riprova" notification.
- History screen: a "Segnalazioni" section listing `GET /api/requests` (title, level, status, outcome). Keep it to a minimal list in the existing `CallHistoryScreen`.

- [ ] **Step 1: Write failing tests** `parseAlertValid`, `parseAlertMissingRequestIdIsNull`, `parseAlertCanHandleFlag`.
- [ ] **Step 2: Run** `cd android && gradlew.bat testDebugUnitTest`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `gradlew.bat testDebugUnitTest assembleDebug`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(android): request notifications with Chiamami/Ignora/Gestisci tu/Non segnalare più`.

## Task R6: Docs, options, release

**Files:** Modify `README.md` (Italian), `backend/config.yaml` (version `0.4.0`).

- [ ] **Step 1:** Add a README section "Regole: farsi chiamare da un'automazione". It covers:
  - a full automation YAML example: a window open > 10 min with heating on, `level: normale`, `resolved_when` window closed, an `auto_ok` action `climate.turn_off`;
  - a table of the levels;
  - quiet hours and the new options;
  - the meaning of the four buttons;
  - the note that the AI sees the entities exposed to Assist.
- [ ] **Step 2: Run** the full backend suite plus the Android build. Expected: PASS.
- [ ] **Step 3: Commit** `docs: Fase 3 regole ed escalation; add-on 0.4.0`.
