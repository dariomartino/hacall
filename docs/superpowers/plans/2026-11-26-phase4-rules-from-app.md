# Fase 4 — Regole dall'app — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dario describes a rule in words in the app ("chiamami se il cancello resta aperto più di 10 minuti di notte"). The backend asks a text LLM, given his real entities, to draft an HA automation that fires `ha_voice_call_request`. The app shows a readable preview plus YAML, Dario confirms or refines, and the backend creates the automation with the `ha_voice_call` label. The app lists, enables/disables and deletes those automations.

**Architecture:**
- `hacall/automations.py` wraps HA's automation config REST API and the registry/label/validate WS commands. Through it, HA is the only store of rules; the backend keeps no rule table.
- `hacall/rulegen.py` turns text into a validated `Draft`. Validation covers four things:
  - the LLM returns only triggers, conditions and the request fields;
  - the backend builds the automation itself, and its only action is the `ha_voice_call_request` event;
  - every entity must exist;
  - HA's `validate_config` must accept the triggers and conditions.
- Drafts live in memory with a TTL. Creating a rule takes a `draft_id`, never raw automation JSON from the app.

**Tech Stack:**
- Python 3.12, FastAPI, aiohttp, `google-genai`/`openai`, which are already installed through the Pipecat extras. Run tests with `uv run -p 3.12 pytest`.
- Android: Kotlin, Compose, OkHttp.

**Spec:** `docs/superpowers/specs/2026-11-24-ha-voice-call-design.md` §5.4 ("Dall'app"), §9 phase 4. Phase 3 plan: `docs/superpowers/plans/2026-11-25-phase3-rules-escalation.md`.

## Global Constraints

- All earlier constraints hold: API keys never sent to the app or logged; device auth on every route; fail-closed confirmation of critical actions during calls.
- **Generated automations may only fire the event.**
  - `actions` is always exactly `[{"event": "ha_voice_call_request", "event_data": <request>}]`, built by the backend.
  - The LLM output is never used as actions.
  - `mode: single`.
- `<request>` must pass `requests.parse_request` (Phase 3). `allowed_actions` keep their Phase 3 rules:
  - critical domains still need spoken confirmation in a call;
  - `auto_ok` only matters for non-critical actions.
- **Every `entity_id`** anywhere in the triggers, conditions or request must exist in HA's current states. Otherwise the draft is rejected with an Italian message naming the entity.
- **Triggers and conditions** must pass HA's WS `validate_config`. Use HA 2024.10+ syntax: `triggers:` with `trigger: state|numeric_state|time|sun|...`, and `conditions:` with `condition: ...`.
- **Label:** `ha_voice_call`, created if missing via `config/label_registry/create`, and attached to the automation entity via `config/entity_registry/update`. The app's list shows only automations with that label. Hand-written automations Dario labels `ha_voice_call` appear too.
- **Rule LLM:**
  - Gemini when `google_api_key` is set, default model `gemini-flash-latest`;
  - otherwise OpenAI when `openai_api_key` is set, default `gpt-5-mini`;
  - otherwise `POST /api/rules/draft` returns 503 `rules_llm_unavailable`.
  - New optional option `rules_model: ""` overrides the default model.
  - Output must be JSON matching the draft schema. On invalid JSON or a validation error, retry once with the error fed back; then 422 with the Italian reason.
- **Entity catalog for the prompt:**
  - Assist-exposed entities if any, else all states, capped at 800 lines;
  - each line: `entity_id — nome — area — stato`;
  - area from the entity registry, or else from its device's area.
- **Drafts:**
  - in-memory, TTL 30 min, max 20 (oldest evicted);
  - a draft can be refined with `previous_draft_id` plus new text, so the LLM gets the previous draft and the change request;
  - creating consumes the draft.
- **Automation id:** a new uuid hex used as the config id. Alias and description in Italian come from the draft. `description` stores the readable summary, so the list shows it.
- **Initial rule pack (spec: "pacchetto di regole iniziali proposte"):** the old `preconfigured_triggers.py` is not in this repo. Ruling: replace it with 6 example sentences in the app's "Nuova regola" screen that Dario can tap to prefill the text, for example window open with heating on, gate open at night, water leak, nobody home with lights on. Nothing is created automatically.

## Review Focus

1. **An LLM draft that tries to add other actions** (e.g. `actions: [{service: lock.unlock}]`) or extra top-level keys must not end up in the automation. The created config has only the event action. Test: `test_draft_ignores_llm_actions_and_builds_event_only` (P2).
2. **A draft referencing a non-existent entity** (an LLM-invented `binary_sensor.cancello`) is rejected with the entity named, and nothing is created. Test: `test_draft_rejects_unknown_entity` (P2).
3. **Creating with an expired or unknown draft_id** ⇒ 404, nothing created. A draft can't be created twice. Test: `test_create_consumes_draft_once` (P3).
4. **Deleting or toggling an automation without the `ha_voice_call` label** via the API is refused (404), so the app can't touch Dario's other automations. Test: `test_rules_api_refuses_unlabeled_automation` (P3).
5. **HA rejects the triggers** (`validate_config` error) ⇒ one retry with the error, then a 422 with HA's message in Italian context. Test: `test_draft_retries_once_on_validation_error` (P2).

---

## Task P1: HA automation, registry and catalog helpers

**Files:**
- Create `backend/hacall/automations.py`.
- Modify `backend/hacall/ha.py` (generic `command()` public wrapper and REST helper).
- Tests: `backend/tests/test_automations.py`; extend `backend/tests/fake_ha.py`. The fake needs:
  - WS commands `config/entity_registry/list`, `config/entity_registry/update`, `config/device_registry/list`, `config/area_registry/list`, `config/label_registry/list`, `config/label_registry/create`, `validate_config`;
  - REST `GET|POST|DELETE /api/config/automation/config/{id}` with Bearer token check.
  - Creating an automation config adds an `automation.<slug(alias)>` state plus an entity-registry entry with `unique_id = id`.

**Interfaces:**
- `HAClient.command(msg: dict) -> Any` is a public alias of `_command`.
- `HAClient.rest(method: str, path: str, json: dict | None = None) -> Any`:
  - The base URL is derived from the WS URL: scheme ws→http and wss→https; strip a trailing `/websocket`; append `/api` unless the result already ends with `/api`. So `ws://supervisor/core/websocket` gives `http://supervisor/core/api`, and `ws://h:8123/api/websocket` gives `http://h:8123/api`.
  - It sends a Bearer token and raises `HAError(f"http {status}")` on any status ≥ 400.
- `automations.py`:
  - `LABEL = "ha_voice_call"`.
  - `@dataclass Rule(id: str, entity_id: str | None, alias: str, description: str, enabled: bool, last_triggered: str | None)`.
  - `async ensure_label(ha) -> str` returns the label_id.
  - `async create_automation(ha, config: dict) -> Rule`:
    - POSTs the config under a new uuid hex;
    - waits up to 10 s, polling the entity registry every 0.25 s, for the `automation` entity with that unique_id;
    - attaches the label, keeping the entity's existing labels;
    - raises `HAError("automation_not_registered")` on timeout.
  - `async list_rules(ha) -> list[Rule]`: automation entities whose registry labels include the label id. alias/description come from the config, and enabled is state `on`.
  - `async get_rule_config(ha, rule_id) -> dict` and `async set_enabled(ha, rule_id, enabled: bool)` (`automation.turn_on`/`turn_off`) both raise `KeyError` unless rule_id is a labeled automation.
  - `async delete_rule(ha, rule_id)` raises the same `KeyError`.
  - `async entity_catalog(ha, exposed: set[str] | None, cap: int = 800) -> list[str]`: lines `entity_id — nome — area — stato`.
  - `async validate(ha, triggers: list, conditions: list) -> str | None` returns HA's error message, or None if valid.

- [ ] **Step 1: Write failing tests**
  - `test_rest_base_url_derivation`: the two URLs above, plus a `wss://` case.
  - `test_create_automation_labels_entity`
  - `test_create_keeps_existing_labels`
  - `test_list_rules_only_labeled`
  - `test_set_enabled_and_delete_refuse_unlabeled`
  - `test_entity_catalog_area_from_device`
  - `test_validate_returns_ha_error`
- [ ] **Step 2: Run** `uv run -p 3.12 pytest tests/test_automations.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(automations): HA automation config, labels, registries, entity catalog`.

## Task P2: Rule generator

**Files:**
- Create `backend/hacall/rulegen.py`.
- Modify `backend/hacall/settings.py` and `backend/config.yaml` (`rules_model`).
- Tests: `backend/tests/test_rulegen.py`.

**Interfaces:**
- `class TextLLM(Protocol): async def json(self, system: str, user: str) -> dict`. Implementations:
  - `GeminiTextLLM(api_key, model)`: google-genai `client.aio.models.generate_content` with `response_mime_type="application/json"`.
  - `OpenAITextLLM(api_key, model)`: chat completions with `response_format={"type": "json_object"}`.
- `build_text_llm(settings) -> TextLLM | None` follows the provider rule in Global Constraints.
- Draft schema the LLM must return:

  ```
  {"alias": str, "summary": str (Italian, 1-3 sentences, readable),
   "triggers": [ ... ], "conditions": [ ... ],
   "request": {title, context, level, entities, allowed_actions, resolved_when}}
  ```

- `@dataclass Draft(id: str, text: str, summary: str, alias: str, automation: dict, yaml: str, created_at: float)`.
- `async generate_draft(ha, llm: TextLLM, text: str, previous: Draft | None, exposed: set[str] | None) -> Draft`. Raises `RuleError(message_it: str)`. Steps:
  1. Build the system prompt: role, schema, rules, two few-shot examples, the entity catalog from P1, the current date/time. The rules are:
     - only the listed entity_ids;
     - HA 2024.10+ trigger syntax;
     - levels;
     - `resolved_when` only when the condition clearly reverses;
     - `auto_ok` only for obviously safe non-critical actions;
     - Italian texts.
  2. Call `llm.json`.
  3. Validate:
     - required keys and types;
     - every `entity_id` string found anywhere in triggers, conditions and request (recursive walk; values may be str or list) must exist in `ha.all_states()`;
     - `parse_request(request, None, now)`;
     - `automations.validate(...)`.
  4. On failure, retry once, adding the error to the user message. On a second failure, raise `RuleError`.
  5. Build the automation:

     ```
     {"alias", "description": summary, "triggers", "conditions",
      "actions": [{"event": "ha_voice_call_request", "event_data": request}], "mode": "single"}
     ```

     Drop every other LLM key.
  6. `yaml` comes from `yaml.safe_dump(automation, allow_unicode=True, sort_keys=False)`. Add `pyyaml` to the deps only if it is not already importable.
- `class DraftStore(ttl: float = 1800, max_items: int = 20)` with `put(d)`, `get(id) -> Draft | None` (expired ⇒ None), and `pop(id) -> Draft | None`.

- [ ] **Step 1: Write failing tests**, with a fake `TextLLM` returning scripted dicts and FakeHA from P1:
  - `test_draft_builds_event_only_automation`
  - `test_draft_ignores_llm_actions_and_builds_event_only`
  - `test_draft_rejects_unknown_entity`
  - `test_draft_retries_once_on_validation_error`
  - `test_draft_refine_passes_previous_to_llm`
  - `test_draft_rejects_bad_request_fields` (e.g. level `altissimo`)
  - `test_build_text_llm_provider_choice`
  - `test_draft_store_ttl_and_eviction`
- [ ] **Step 2: Run** `uv run -p 3.12 pytest tests/test_rulegen.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(rulegen): text-to-automation drafts with validation`.

## Task P3: Rules API

**Files:**
- Modify `backend/hacall/api.py`: routes, `app.state.drafts`, `app.state.text_llm` built at startup.
- Tests: `backend/tests/test_api.py` (or a new `backend/tests/test_rules_api.py`).

**Interfaces** (device auth on all routes):
- `POST /api/rules/draft` with body `{"text": str (1..500), "previous_draft_id": str | null}`. It returns `{"draft_id", "summary", "alias", "level", "yaml"}`. Errors:
  - 503 `rules_llm_unavailable`;
  - 404 for an unknown previous draft;
  - 422 `{"detail": message_it}` for a `RuleError`;
  - 502 `ha_unavailable` for an `HAError`.
- `POST /api/rules` with body `{"draft_id"}` ⇒ 201 `Rule` JSON. It pops the draft. Errors: 404 for an unknown or expired draft; 502 for an HA error.
- `GET /api/rules` ⇒ list of `Rule` JSON.
- `GET /api/rules/{id}` ⇒ `{**Rule, "yaml"}`; 404 if not labeled.
- `PUT /api/rules/{id}/enabled` with body `{"enabled": bool}` ⇒ 204; 404 if not labeled.
- `DELETE /api/rules/{id}` ⇒ 204; 404 if not labeled.

- [ ] **Step 1: Write failing tests**
  - `test_draft_then_create_rule`
  - `test_create_consumes_draft_once`
  - `test_rules_api_refuses_unlabeled_automation`
  - `test_draft_503_without_llm`
  - `test_draft_422_message`
  - `test_toggle_and_delete_rule`
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(api): rules draft/create/list/toggle/delete`.

## Task P4: Android "Regole" screen

**Files:**
- Modify:
  - `android/app/src/main/java/com/dario/hacall/network/BackendApi.kt` (DTOs + 6 calls);
  - `android/app/src/main/java/com/dario/hacall/ui/navigation/Screen.kt` and `NavGraph.kt` (top-level "Regole" destination).
- Create:
  - `android/app/src/main/java/com/dario/hacall/ui/rules/RulesScreen.kt` and `RulesViewModel.kt`;
  - `android/app/src/main/java/com/dario/hacall/ui/rules/NewRuleScreen.kt` and `NewRuleViewModel.kt`.
- Tests: `android/app/src/test/...` view-model tests with a fake API.

**Behaviour:**
- **Regole list:**
  - each row shows alias, summary, an enabled switch and last triggered;
  - long-press or a menu offers "Elimina", with a confirm dialog;
  - tapping a row shows the YAML in a dialog;
  - a FAB opens "Nuova regola";
  - pull-to-refresh, or a refresh button.
- **Nuova regola:**
  - a multiline text field;
  - 6 example chips that prefill the text. They are worded so the LLM finds Dario's entities by name:
    1. "Chiamami se una finestra resta aperta più di 10 minuti con il riscaldamento acceso"
    2. "Chiamami se il cancello resta aperto più di 10 minuti di notte"
    3. "Chiamami subito se c'è una perdita d'acqua"
    4. "Avvisami se esco di casa e restano luci accese"
    5. "Avvisami se la lavatrice ha finito"
    6. "Chiamami se la porta d'ingresso si apre di notte"
  - "Genera" calls draft, with a loading state;
  - the preview card shows the summary, the level badge and a collapsible YAML block;
  - "Crea regola" calls create, shows a snackbar and goes back to the list;
  - "Modifica" sends a new text with `previous_draft_id`;
  - errors (422 message, 503, network) appear inline in Italian.
- All network work runs off the main thread, as the existing view models do. Strings are Italian.

- [ ] **Step 1: Write failing tests**
  - `newRuleGenerateShowsPreview`
  - `newRuleRefineSendsPreviousDraftId`
  - `newRuleErrorShowsMessage`
  - `rulesToggleCallsApi`
- [ ] **Step 2: Run** `cd android && ./gradlew.bat testDebugUnitTest`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `./gradlew.bat testDebugUnitTest assembleDebug`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(android): Regole screen with text-to-rule creation`.

## Task P5: Docs and release

**Files:** Modify `README.md` (Italian), `backend/config.yaml` (version `0.5.0`).

- [ ] **Step 1:** Add a README section "Creare una regola dall'app". It covers:
  - the flow;
  - which LLM is used and the `rules_model` option;
  - that only the call event is ever created;
  - the `ha_voice_call` label;
  - that rules can also be edited in HA.
- [ ] **Step 2: Run** the full backend suite plus the Android build. Expected: PASS.
- [ ] **Step 3: Commit** `docs: Fase 4 regole dall'app; add-on 0.5.0`.
