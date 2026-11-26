# Fase 5 — Sentinel (rilevamento autonomo) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The backend watches HA on its own and asks for Dario's input only when something really needs it. Deterministic detectors find candidates. A cheap text-LLM triage confirms or discards each one and writes the call context. Every confirmed candidate goes through the Phase 3 escalation. Target: **at most 2 unrequested calls per week**.

**Architecture:**
- `hacall/sentinel/` package:
  - `registry.py` holds the entity→area/device_class map, refreshed from the HA registries.
  - `detectors.py` holds pure detector functions over a snapshot.
  - `engine.py` tracks durations, evaluates every 60 s and on state changes, dedupes and checks suppressions.
  - `triage.py` handles the LLM confirm/discard, the hourly budget and negative examples.
- The engine submits through `Escalation.submit(data, None)` with `dedupe_key = "sentinel:<detector>:<subject>"`.
- The detectors know nothing about escalation, and the escalation knows nothing about the Sentinel.

**Tech Stack:** Python 3.12, asyncio, pytest (`uv run -p 3.12 pytest`). Text LLM via `hacall.rulegen.build_text_llm` (Gemini with lite fallback / OpenAI). No Android changes.

**Spec:** `docs/superpowers/specs/2026-11-24-ha-voice-call-design.md` §8, §6. Phase 3/4 plans in `docs/superpowers/plans/`.

## Global Constraints

- All earlier constraints hold: keys never logged; escalation rules (levels, quiet hours, dedupe, anti-spam, resolved auto-cancel) apply unchanged, because the Sentinel only calls `Escalation.submit`.
- New add-on options, all optional, existing installs unaffected:
  - `sentinel_enabled: true`;
  - `sentinel_disabled_detectors: []` (detector ids);
  - `sentinel_window_open_min: 15`;
  - `sentinel_door_night_min: 10`;
  - `sentinel_unavailable_min: 30`;
  - `sentinel_battery_pct: 10`;
  - `sentinel_high_power_w: 200`;
  - `sentinel_llm_per_hour: 20`;
  - `sentinel_max_calls_per_week: 2`.
- Detectors (id → level → condition). "Night" means the quiet-hours window from Phase 3 settings. "Away" means every `person.*` is `not_home`; with no `person` entity the away detectors are off.
  - `window_open_climate` → `normale`. A `binary_sensor` with device_class `window` or `door` has been `on` for more than `sentinel_window_open_min`, while a `climate.*` in the **same area** has hvac state not `off`. Resolved when the sensor is `off`.
  - `away_left_on` → `normale`. Away for more than 10 min, and any of: a climate not `off`; a `light.*` `on`; a `cover` with device_class `garage` or `gate` `open`; a `switch.*` `on` whose device has a `sensor` with device_class `power` above `sentinel_high_power_w`. One candidate per away period, listing all the items. Resolved when nobody is away any more. Ruling: arriving home closes it; the items themselves are not tracked.
  - `safety_alarm` → `urgente`. A `binary_sensor` with device_class `moisture`, `smoke`, `gas`, `carbon_monoxide` or `safety` turns `on`, or a `siren.*` turns `on`, or an `alarm_control_panel` is `triggered`. This fires immediately, with no duration. Resolved when it returns to off or disarmed.
  - `door_open_night` → `normale`. A `binary_sensor` with device_class `door` or `garage_door`, or a `cover` with device_class `garage` or `gate`, has been open for more than `sentinel_door_night_min` during the night. Resolved when it closes.
  - `critical_unavailable` → `normale`. An `alarm_control_panel`, `lock` or `valve`, or a `binary_sensor` with device_class moisture, smoke, gas or carbon_monoxide, has been `unavailable` for more than `sentinel_unavailable_min`. Resolved when it is available again.
  - `low_battery` → `info`. A `sensor` with device_class `battery` below `sentinel_battery_pct`, on a device that also has an entity from the critical set above. Resolved when it goes back above the threshold.
- Candidate → request:
  - `title`: an Italian, detector-specific title naming the area or entity name;
  - `context`: from triage, or from the detector's template if there is no LLM;
  - `level`: the detector level, possibly lowered by triage;
  - `entities`: the involved entity ids;
  - `resolved_when`: the conditions listed above;
  - `dedupe_key`: `sentinel:<detector_id>:<entity_id or area or "home">`;
  - `allowed_actions: []`. Ruling: the Sentinel proposes no actions; Dario acts in the call, where the normal tool rules apply.
- Triage (text LLM, same provider rules as Phase 4):
  - The input is the candidate, the involved entity states, the area and time, and up to 10 negative examples. Negative examples are past Sentinel requests with status `ignored` and the same detector.
  - The output JSON is `{"confirm": bool, "level": "info|normale|urgente", "context": str ≤ 500}`.
  - The level is clamped so it never exceeds the detector's level, **except** `safety_alarm`, which is always `urgente` and skips triage entirely.
  - When the hourly budget is exhausted, there is no LLM, or the call fails or times out (20 s), the candidate passes with the detector level and the template context. Ruling: fail open, because a missed real problem costs more than one extra notification.
- Weekly cap: Sentinel requests at level `normale` beyond `sentinel_max_calls_per_week` in a rolling 7 days are submitted as `info`. That means a notification only, never a call. `urgente` is never capped. Counted from the store: `requests` with a `sentinel:` dedupe_key and level `normale`, not suppressed.
- Suppressed keys (Phase 3 "Non segnalare più") make the engine skip that candidate before triage, so no LLM cost is spent.
- A candidate whose dedupe_key already has an open escalation is not re-triaged, which saves LLM budget.
- The registry refreshes at start, on HA reconnect, and every 30 min. A detector with no matching entities is silent.
- History shows why the Sentinel called: the request `context` starts with `[Sentinel · <detector label IT>]`.

## Review Focus

1. **Flapping window sensor** (open 14 min, closed 1 s, open again): the duration resets on close, so no candidate fires before 15 continuous minutes. Test: `test_window_duration_resets_on_close` (S2).
2. **Smoke at 03:00:** it becomes `urgente` immediately with no triage and no cap, and calls through quiet hours via escalation. Test: `test_safety_alarm_bypasses_triage_and_cap` (S3).
3. **A third `normale` Sentinel request in the same week** is downgraded to `info`, so it notifies but never calls. Test: `test_weekly_cap_downgrades_to_info` (S3).
4. **LLM down or over budget:** the candidate still passes at the detector level (fail open), and the budget is not exceeded. Test: `test_triage_fail_open_and_budget` (S3).
5. **No `person` entities in HA:** the away detectors stay silent and never fire with "nobody home". Test: `test_away_detector_needs_person_entities` (S1).

---

## Task S1: Registry map and detectors

**Files:**
- Create `backend/hacall/sentinel/__init__.py`, `backend/hacall/sentinel/registry.py`, `backend/hacall/sentinel/detectors.py`.
- Tests: `backend/tests/test_sentinel_detectors.py`.

**Interfaces:**
- `@dataclass EntityInfo(entity_id: str, name: str, area: str | None, device_id: str | None, device_class: str | None)`.
- `async load_registry(ha) -> dict[str, EntityInfo]`. It reuses the WS commands from Phase 4 `automations.py`. Area comes from the entity, else from its device. device_class comes from the state attribute `device_class`, else from the registry `device_class` / `original_device_class`.
- `@dataclass Candidate(detector: str, level: str, subject: str, title: str, context: str, entities: list[str], resolved_when: list[dict])`.
- `@dataclass Snapshot(states: dict[str, dict], since: dict[str, float], now: float, local_now: datetime, night: bool, registry: dict[str, EntityInfo])`. Here `since[eid]` is the time the entity entered its current state.
- Each detector is `def <id>(s: Snapshot, cfg: SentinelConfig) -> list[Candidate]`. `DETECTORS: dict[str, Callable]` maps id → function, and `LABELS: dict[str, str]` holds the Italian labels.
- `SentinelConfig` is a dataclass of the option values, built from Settings via `SentinelConfig.from_settings(s)`.

- [ ] **Step 1: Write failing tests**, one or more per detector with hand-built Snapshots:
  - `test_window_open_with_climate_same_area`
  - `test_window_open_other_area_no_candidate`
  - `test_away_left_on_lists_items`
  - `test_away_detector_needs_person_entities`
  - `test_safety_alarm_immediate`
  - `test_door_open_night_only_at_night`
  - `test_critical_unavailable_after_threshold`
  - `test_low_battery_only_critical_devices`
  - `test_registry_area_from_device`
- [ ] **Step 2: Run** `uv run -p 3.12 pytest tests/test_sentinel_detectors.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(sentinel): registry map and deterministic detectors`.

## Task S2: Engine

**Files:**
- Create `backend/hacall/sentinel/engine.py`.
- Modify `backend/hacall/settings.py` and `backend/config.yaml` (options from the Global Constraints).
- Tests: `backend/tests/test_sentinel_engine.py`.

**Interfaces:**
- `Sentinel(deps, escalation, triage, cfg: SentinelConfig, now=time.time, local_now=datetime.now, interval=60.0)` with methods:
  - `async start()`: loads the registry, seeds `since` from the states' `last_changed`, registers the HA state listener, and starts the periodic evaluation plus the 30 min registry refresh;
  - `close()`;
  - `async evaluate()`: runs the enabled detectors and, for each candidate:
    1. skips suppressed keys;
    2. skips keys with an open escalation;
    3. runs triage;
    4. applies the weekly cap;
    5. submits.
- `since` updates on every state change that changes `state`, not on attribute-only changes.
- Night is computed with Phase 3's `quiet_end`/settings logic. Reuse `escalation.quiet_end` or extract a small `in_quiet_hours(now, start, end)` helper there.
- Open-key check: `Escalation` exposes `def open_keys(self) -> set[str]`. Add it in this task.

- [ ] **Step 1: Write failing tests** (fake clock, FakeHA, a fake escalation recording submits, a pass-through triage):
  - `test_window_duration_resets_on_close`
  - `test_candidate_submitted_once_while_open`
  - `test_suppressed_key_skipped_before_triage`
  - `test_disabled_detector_not_run`
  - `test_sentinel_disabled_does_nothing`
  - `test_attribute_change_keeps_since`
  - `test_registry_refresh_on_reconnect`
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(sentinel): evaluation engine with durations and dedupe`.

## Task S3: Triage, budget, weekly cap

**Files:**
- Create `backend/hacall/sentinel/triage.py`.
- Modify `backend/hacall/sentinel/engine.py` (the cap) and `backend/hacall/store.py` (count query).
- Tests: `backend/tests/test_sentinel_triage.py`.

**Interfaces:**
- `Triage(llm: TextLLM | None, per_hour: int, now=time.time)` with `async review(c: Candidate, states: dict, negatives: list[str]) -> Candidate | None`. It returns None when the LLM says the candidate should not be confirmed, and applies the clamp and fail-open rules above.
- `Store.count_requests(dedupe_prefix: str, level: str, since: float) -> int` excludes `suppressed`.
- `Store.recent_requests(dedupe_prefix: str, status: str, limit: int) -> list[CallRequest]` supplies the negative examples.

- [ ] **Step 1: Write failing tests**
  - `test_triage_discard`
  - `test_triage_level_clamped_to_detector`
  - `test_triage_fail_open_and_budget` (budget 2 ⇒ the 3rd call passes without the LLM)
  - `test_safety_alarm_bypasses_triage_and_cap`
  - `test_weekly_cap_downgrades_to_info`
  - `test_negative_examples_passed_to_llm`
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(sentinel): LLM triage with budget and weekly cap`.

## Task S4: Wiring, docs, release

**Files:** Modify `backend/hacall/api.py` (lifespan starts and closes the Sentinel after Escalation, when `sentinel_enabled`), `README.md` (Italian section "Sentinel: quando la casa ti chiama da sola"), `backend/config.yaml` (version `0.6.0`).

- [ ] **Step 1: Write a failing test**, `test_lifespan_starts_sentinel_when_enabled`, which also checks that it is not started when disabled.
- [ ] **Step 2: Implement** the wiring. The README covers:
  - each detector;
  - its level;
  - the options;
  - the weekly cap;
  - how to switch off a single detector;
  - that "Non segnalare più" silences one specific case.
- [ ] **Step 3: Run** the full suite. Expected: PASS.
- [ ] **Step 4: Commit** `feat(sentinel): wire into add-on; docs; add-on 0.6.0`.
