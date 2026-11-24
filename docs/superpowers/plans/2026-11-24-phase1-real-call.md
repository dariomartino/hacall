# Fase 1 — Chiamata reale end-to-end — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dario preme "chiamata di prova" (o chiama l'API), il telefono squilla come una vera chiamata con nome/foto del chiamante scelti da lui, risponde e parla in tempo reale con OpenAI Realtime, che può leggere stati HA ed eseguire servizi consentiti (con conferma vocale per quelli critici).

**Architecture:** Backend nuovo `backend/hacall/` (FastAPI + Pipecat 1.17, SQLite) come add-on HA, raggiunto dall'app via `wss://call.casadario.ovh`. App Android esistente ricollegata: FCM → Telecom → `CallAudioEngine` (AudioRecord/AudioTrack + OkHttp WebSocket) con protocollo binario PCM + JSON. Il vecchio backend `backend/src`, i suoi test e `e2e_tests/` vengono eliminati.

**Tech Stack:** Python 3.12, `pipecat-ai[openai,silero,websocket]==1.17.0`, FastAPI, uvicorn, aiosqlite, aiohttp (client HA), firebase-admin, pytest + pytest-asyncio. Android: Kotlin 1.9.22, Compose, OkHttp, Room, Firebase Messaging, Telecom self-managed.

**Spec:** `docs/superpowers/specs/2026-11-24-ha-voice-call-design.md` (§3, §4, §5.1–5.3, §5.5–5.7, §7, §9 fase 1, §10). Escalation, regole, Sentinel, Gemini/cascade: fasi successive, NON in questo piano.

## Global Constraints

- Nessun codice di produzione che riconosce i test (stringhe magiche, prefissi `test_`, ecc.). I fake vivono solo in `backend/tests/`.
- Python `>=3.12,<3.13`; dipendenze pinnate in `backend/pyproject.toml`; `pipecat-ai==1.17.0`.
- Immagine add-on: base **Debian** (`python:3.12-slim-bookworm`), non Alpine: `onnxruntime` (Silero VAD) non ha wheel musl. Architetture: `amd64`, `aarch64`.
- Dati persistenti solo in `/data` (SQLite `/data/hacall.db`). File utente (service account Firebase) in `addon_config` → `/config/firebase.json`.
- HA: `ws://supervisor/core/websocket` con env `SUPERVISOR_TOKEN` quando gira come add-on; in sviluppo `HA_URL` + `HA_TOKEN`.
- Chiavi API mai inviate all'app né loggate.
- Domìni sempre vietati per `call_service`: `shell_command`, `command_line`, `hassio`, `python_script`, `script`, `homeassistant`, `recorder`.
- Domìni critici di default (conferma vocale obbligatoria): `lock`, `alarm_control_panel`, `valve`, `cover`.
- Conferma critica: attesa massima **3.0 s** della trascrizione del turno utente successivo; in dubbio si rifiuta.
- Token di chiamata: `secrets.token_urlsafe(32)`, monouso per la connessione, scade **120 s** dopo l'emissione se non usato.
- Squillo senza risposta: l'app chiude dopo **45 s** con `POST /api/calls/{id}/decline` body `{"reason":"no_answer"}` (rifiuto: `"rejected"`), senza aprire il WebSocket; il backend marca la chiamata `no_answer` anche da solo dopo **60 s** senza connessione WS.
- Audio wire: PCM16 little-endian mono; uplink **16000 Hz**, downlink **24000 Hz**.
- **Protocollo WS** `wss://<public_url>/ws/call/{call_id}?token=<call_token>`:
  - binario = audio.
  - server→app JSON: `{"type":"ready","call_id":str,"in_sample_rate":16000,"out_sample_rate":24000}` · `{"type":"transcript","role":"user"|"assistant","text":str,"final":bool}` · `{"type":"action","status":"needs_confirmation"|"executed"|"failed"|"rejected","service":str,"entity_id":str,"message":str}` · `{"type":"clear"}` · `{"type":"hangup","reason":str}`.
  - app→server JSON: `{"type":"hangup","reason":"user"|"no_answer"|"error"}` · `{"type":"mute","muted":bool}`.
- **Push FCM** (data-only, `android.priority=high`, `ttl=60s`), tutti i valori stringa: `{"type":"incoming_call","call_id","call_token","title","persona_id","level","ts"}` (`ts` = epoch ms).
- **API REST**: header `Authorization: Bearer <device_key>` su tutto tranne `POST /api/pair`. Errori come `{"detail": str}`.
- Lingua dell'AI e dei messaggi utente: italiano.

## Review Focus

1. Rete mobile che cade a metà chiamata (WS chiuso senza `hangup`) → backend chiude la pipeline, salva la chiamata come `dropped`, l'app termina la Connection Telecom e mostra "chiamata interrotta". Test: `test_ws_drop_marks_call_dropped` (Task B9), `CallAudioEngineTest.socketFailureEndsCall` (Task A3).
2. Dario dice "sì" a una richiesta di conferma ma la trascrizione arriva in ritardo o non arriva → mai esecuzione senza un `AFFIRMATIVE` del turno giusto. Test: `test_confirm_waits_for_late_transcript`, `test_confirm_times_out_rejects`, `test_confirm_ignores_turn_before_request` (Task B6).
3. Push arrivata in ritardo (telefono in Doze) o duplicata → call scaduta non squilla; stessa `call_id` non crea due Connection. Test: `FcmPayloadTest.staleCallIgnored`, `FcmPayloadTest.duplicateCallIdIgnored` (Task A2).
4. Token di chiamata riusato o di un'altra chiamata → WS chiuso con code 4401 prima di avviare la pipeline (nessun costo OpenAI). Test: `test_ws_rejects_reused_token`, `test_ws_rejects_token_of_other_call` (Task B9).
5. Chiave OpenAI errata/quota esaurita → la chiamata non resta muta: il bot non parte, l'app riceve `hangup` reason `ai_unavailable` e mostra il motivo; la chiamata è salvata `failed`. Test: `test_bot_start_failure_hangs_up` (Task B9).

---

## Struttura file

```
backend/
  pyproject.toml            # deps pinnate, pytest config
  Dockerfile  config.yaml  build.yaml  run.sh
  hacall/
    __init__.py
    settings.py      # Settings, VoiceProfile, load_settings()
    store.py         # Store (SQLite): devices, personas, calls, transcript, actions
    auth.py          # pairing, device key, call token
    confirm.py       # parse_confirmation_intent (porting dal vecchio action_executor)
    ha.py            # HAClient (WS)
    push.py          # Pusher (FCM)
    tools.py         # ToolPolicy, ConfirmationGate, register_ha_tools()
    serializer.py    # HACallSerializer
    voice.py         # build_llm(profile, settings)
    bot.py           # run_call(websocket, call, deps)
    calls.py         # CallService (create/ring/state/history)
    api.py           # FastAPI app factory create_app(deps)
    main.py          # entrypoint uvicorn
  tests/
    conftest.py  fake_ha.py  fake_push.py
    test_*.py
  scripts/smoke_call.py     # client "telefono finto" per prova manuale con chiave vera
android/app/src/main/java/com/dario/hacall/
  network/BackendApi.kt  network/CallProtocol.kt  network/WebSocketCallClient.kt (riscritto)
  audio/CallAudioEngine.kt  (nuovo; usa AudioRecorder/AudioTrackPlayer)
  data/persona/*            (nuovo)
  service/*                 (modificati)
  ui/settings/*  ui/call/*  ui/personas/* (nuovo)
```

---

## Backend

### Task B1: Scaffold, rimozione vecchio codice, settings

**Files:**
- Delete: `backend/src/`, `backend/tests/`, `e2e_tests/`, `backend/requirements.txt`, `HANDOVER_CLAUDE.md` (sostituito dal design), `README.md` (riscritto in Task B10)
- Before deleting: copy `backend/src/action_executor.py` regex section to `backend/hacall/confirm.py` (Task B3 uses it) and `e2e_tests/fixtures/mock_ha_server.py` to `backend/tests/fake_ha.py` (Task B4 adapts it)
- Create: `backend/pyproject.toml`, `backend/hacall/__init__.py`, `backend/hacall/settings.py`, `backend/tests/conftest.py`, `backend/tests/test_settings.py`

**Interfaces:**
- Produces:
  - `class VoiceProfile(BaseModel)`: `name: str`, `type: Literal["openai_realtime"]` (fase 1; altri tipi in fase 2), `model: str = "gpt-realtime"`, `voice: str = "marin"`.
  - `class Settings(BaseModel)`: `public_url: str`, `pairing_code: str`, `openai_api_key: str`, `voice_profiles: list[VoiceProfile]`, `default_voice_profile: str`, `critical_domains: list[str]`, `readable_domains: list[str]`, `allowed_services: list[str]` (formato `domain.service`), `ha_url: str`, `ha_token: str`, `firebase_credentials_path: str`, `data_dir: Path`.
  - `def load_settings(options_path: Path = Path("/data/options.json"), env: Mapping[str,str] = os.environ) -> Settings`
  - `def get_profile(settings: Settings, name: str | None) -> VoiceProfile` — `None` ⇒ default; nome sconosciuto ⇒ `KeyError`.

- [ ] **Step 1: Tests** in `test_settings.py`:
  - `test_loads_options_json(tmp_path)`: options con 1 profilo → `settings.voice_profiles[0].voice == "marin"`, `settings.ha_url == "ws://supervisor/core/websocket"` quando env ha `SUPERVISOR_TOKEN="x"` e `settings.ha_token == "x"`.
  - `test_env_overrides_for_dev`: env `HA_URL`, `HA_TOKEN` senza `SUPERVISOR_TOKEN` → usati.
  - `test_pairing_code_generated_and_persisted(tmp_path)`: `pairing_code` vuoto → generato (8 cifre), salvato in `data_dir/pairing_code`; seconda `load_settings` restituisce lo stesso.
  - `test_default_profile_must_exist`: `default_voice_profile="nope"` → `ValueError`.
  - `test_critical_domains_default == ["lock","alarm_control_panel","valve","cover"]`.
- [ ] **Step 2:** `cd backend && uv run pytest tests/test_settings.py -v` → FAIL (modulo mancante).
- [ ] **Step 3:** Implementa `settings.py`. `pyproject.toml` deps: `pipecat-ai[openai,silero,websocket]==1.17.0`, `fastapi`, `uvicorn[standard]`, `aiosqlite`, `aiohttp`, `firebase-admin`; dev: `pytest`, `pytest-asyncio`, `httpx`. `asyncio_mode = "auto"`.
- [ ] **Step 4:** test → PASS.
- [ ] **Step 5:** Commit `refactor: replace Gemini backend with hacall scaffold and settings`.

### Task B2: Store SQLite

**Files:** Create `backend/hacall/store.py`, `backend/tests/test_store.py`

**Interfaces:**
- Produces `class Store` con `@classmethod async def open(cls, path: Path) -> Store`, `async def close()`, e:
  - `add_device(name: str, key_hash: str) -> int`; `get_device_by_key_hash(key_hash: str) -> Device | None`; `set_fcm_token(device_id: int, token: str)`; `fcm_tokens() -> list[str]`; `drop_fcm_token(token: str)`.
  - `replace_personas(device_id: int, personas: list[Persona])`; `get_persona(persona_id: str) -> Persona | None`; `default_persona() -> Persona | None`.
  - `create_call(call: CallRecord)`; `update_call(call_id: str, **fields)`; `get_call(call_id) -> CallRecord | None`; `list_calls(limit: int, offset: int) -> list[CallRecord]`.
  - `add_transcript(call_id, role: str, text: str)`; `transcript(call_id) -> list[TranscriptLine]`; `add_action(call_id, service, entity_id, status, message)`; `actions(call_id) -> list[ActionLine]`.
- Dataclass: `Device(id, name, key_hash, fcm_token)`, `Persona(id: str, name: str, ai_name: str, tone: Literal["informale","formale"], voice_profile: str | None, is_default: bool)`, `CallRecord(call_id, title, context, persona_id, voice_profile, status: Literal["ringing","active","completed","no_answer","rejected","dropped","failed"], call_token_hash, token_expires_at: float, token_used: bool, created_at: float, answered_at: float|None, ended_at: float|None, end_reason: str|None)`.
- Schema creato all'apertura con `PRAGMA user_version` per migrazioni future.

- [ ] **Step 1:** Tests: `test_device_roundtrip`, `test_fcm_tokens_unique_and_drop`, `test_personas_replace_keeps_single_default` (due default in input → `ValueError`), `test_call_lifecycle_update_and_list_order_desc`, `test_transcript_and_actions_ordered`, `test_reopen_persists(tmp_path)`.
- [ ] **Step 2:** FAIL. **Step 3:** implementa con `aiosqlite`. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(backend): sqlite store`.

### Task B3: Conferma vocale (porting) e auth

**Files:** Create `backend/hacall/confirm.py`, `backend/hacall/auth.py`, `backend/tests/test_confirm.py`, `backend/tests/test_auth.py`

**Interfaces:**
- `class Intent(Enum): AFFIRMATIVE, NEGATIVE, AMBIGUOUS`; `def parse_confirmation_intent(text: str) -> Intent` — porting delle regex del vecchio `action_executor.py` (pattern e precedenze identici), **senza** l'eccezione hardcoded sull'irrigazione.
- `auth.py`: `def hash_secret(s: str) -> str` (sha256 hex); `async def pair(store, settings, code: str, device_name: str) -> str` (ritorna device key `token_urlsafe(32)`; codice errato ⇒ `PermissionError`); `async def device_from_header(store, authorization: str | None) -> Device` (⇒ `PermissionError`); `def new_call_token() -> tuple[str, str]` (token, hash); `async def consume_call_token(store, call_id: str, token: str, now: float) -> CallRecord` (verifica hash con `hmac.compare_digest`, non scaduto, non usato; segna usato; ⇒ `PermissionError`).
- Rate limit pairing: max 5 tentativi falliti per 10 min (in memoria) ⇒ `PermissionError("too_many_attempts")`.

- [ ] **Step 1:** Tests:
  - confirm: parametrizzato — `"sì"`, `"sì, procedi"`, `"va bene, fallo"` → AFFIRMATIVE; `"no"`, `"no, non spegnerlo"`, `"lascia stare"`, `"aspetta"` → NEGATIVE; `"forse"`, `""`, `"boh, più tardi"` → AMBIGUOUS; `"non confermo"` → NEGATIVE.
  - auth: `test_pair_wrong_code_rejected`, `test_pair_rate_limited_after_5`, `test_device_from_header_ok_and_bad`, `test_call_token_single_use`, `test_call_token_expired`, `test_call_token_wrong_call`.
- [ ] **Step 2–4:** FAIL → implementa → PASS.
- [ ] **Step 5:** Commit `feat(backend): confirmation intent and auth`.

### Task B4: Client Home Assistant

**Files:** Create `backend/hacall/ha.py`, adapt `backend/tests/fake_ha.py` (fake server WS HA con aiohttp: auth, `get_states`, `call_service`, `subscribe_events`, `fire_event`), `backend/tests/test_ha.py`

**Interfaces:**
- `class HAClient`: `__init__(url: str, token: str)`; `async start()` (connette, auth, carica stati, sottoscrive `state_changed`, riconnette con backoff 1→30 s); `async stop()`; `connected: bool`; `get_state(entity_id) -> dict | None` (dalla cache: `{"entity_id","state","attributes","last_changed"}`); `async call_service(domain: str, service: str, data: dict) -> None` (⇒ `HAError(message)`); `async fire_event(event_type: str, data: dict) -> None`.

- [ ] **Step 1:** Tests: `test_auth_and_initial_states`, `test_state_cache_updates_on_event`, `test_call_service_success_and_error`, `test_reconnects_after_server_drop`, `test_bad_token_raises_on_start`.
- [ ] **Step 2–4:** FAIL → implementa → PASS.
- [ ] **Step 5:** Commit `feat(backend): home assistant ws client`.

### Task B5: Push FCM

**Files:** Create `backend/hacall/push.py`, `backend/tests/fake_push.py`, `backend/tests/test_push.py`

**Interfaces:**
- `class Pusher(Protocol)`: `async def send_incoming_call(tokens: list[str], payload: dict[str,str]) -> list[str]` (ritorna token non più validi).
- `class FirebasePusher(Pusher)`: `__init__(credentials_path: str)`; usa `firebase_admin.messaging.send` in `asyncio.to_thread`; `AndroidConfig(priority="high", ttl=60)`; `UnregisteredError` ⇒ token restituito come invalido.
- `def incoming_call_payload(call_id, call_token, title, persona_id, level, now_ms) -> dict[str,str]` (chiavi esatte da Global Constraints, tutti stringa).
- `fake_push.FakePusher` registra i messaggi (solo test).

- [ ] **Step 1:** Tests: `test_payload_all_strings_and_keys`, `test_firebase_pusher_reports_unregistered` (monkeypatch `messaging.send`).
- [ ] **Step 2–5:** FAIL → implementa → PASS → commit `feat(backend): fcm pusher`.

### Task B6: Tool HA, perimetro e ConfirmationGate

**Files:** Create `backend/hacall/tools.py`, `backend/tests/test_tools.py`

**Interfaces:**
- Consumes: `HAClient` (B4), `parse_confirmation_intent` (B3), `Settings` (B1).
- `@dataclass class CallScope`: `entities: list[str]`, `allowed_actions: list[AllowedAction]`; `AllowedAction(service: str, entity_id: str, data: dict)`.
- `class ConfirmationGate`: `__init__(timeout: float = 3.0)`; `on_user_turn(text: str)` (incrementa contatore, salva testo, sveglia gli attesi); `request(action_key: str)` (memorizza contatore corrente); `async def confirmed(action_key: str) -> bool` (attende fino a `timeout` un turno con indice > quello della richiesta; True solo se `AFFIRMATIVE`; nessuna richiesta pendente ⇒ False).
- `class ToolPolicy`: `__init__(settings, scope: CallScope)`; `can_read(entity_id) -> bool` (entità dello scope o dominio in `readable_domains`); `check_call(domain, service, entity_id, data) -> Literal["ok","critical","forbidden"]` (vietati globali ⇒ forbidden; deve combaciare con una `AllowedAction` dello scope **o** `domain.service` in `settings.allowed_services`; dominio in `critical_domains` ⇒ critical).
- `def register_ha_tools(llm, ha: HAClient, policy: ToolPolicy, gate: ConfirmationGate, on_action: Callable[[ActionEvent], Awaitable[None]], on_end: Callable[[], Awaitable[None]]) -> ToolsSchema` — registra con `llm.register_function(...)` i tool:
  - `get_state(entity_id: str)` → `{"state","attributes"}` o `{"error":"not_allowed"|"not_found"}`.
  - `call_service(domain: str, service: str, entity_id: str, data: object = {}, confirm: bool = false)` → `{"status":"executed"}` | `{"status":"needs_confirmation","say":"Chiedi conferma esplicita a Dario"}` | `{"status":"rejected","reason":...}` | `{"status":"failed","error":...}`; critical+`confirm=false` ⇒ `gate.request`; critical+`confirm=true` ⇒ `await gate.confirmed`.
  - `end_call()` → chiama `on_end` dopo che il bot ha finito di parlare (risultato `{"status":"ending"}`).
- `ActionEvent(status, service, entity_id, message)` → usato da B8 per il frame `action`.

- [ ] **Step 1:** Tests (`FakeHA` minimale in-memory, `register_function` su un oggetto finto che salva gli handler e li invoca con un `FunctionCallParams`-like):
  - `test_forbidden_domain_rejected` (`shell_command.x`), `test_not_in_scope_rejected`, `test_allowed_action_executes`, `test_global_allowed_service_executes`
  - `test_critical_requires_confirmation_then_executes_on_yes`
  - `test_confirm_waits_for_late_transcript` (risposta "sì" arriva 1 s dopo la chiamata `confirm=true` ⇒ executed)
  - `test_confirm_times_out_rejects` (nessun turno in 3 s ⇒ rejected, HA non chiamato)
  - `test_confirm_ignores_turn_before_request` ("sì" detto prima di `request` ⇒ non conta)
  - `test_confirm_negative_rejects` ("no, lascia stare")
  - `test_get_state_out_of_perimeter`
  - `test_ha_error_reported_failed`
- [ ] **Step 2–4:** FAIL → implementa → PASS.
- [ ] **Step 5:** Commit `feat(backend): ha tools with perimeter and confirmation gate`.

### Task B7: Serializer del protocollo

**Files:** Create `backend/hacall/serializer.py`, `backend/tests/test_serializer.py`

**Interfaces:**
- `class HACallSerializer(FrameSerializer)` (Pipecat 1.17 `pipecat.serializers.base_serializer`): `InputParams(audio_in_sample_rate=16000, audio_out_sample_rate=24000)`.
  - `serialize`: `AudioRawFrame` ⇒ bytes PCM ricampionati a 24 kHz (`_resample_audio_out`); `InterruptionFrame` ⇒ `'{"type":"clear"}'` (e `_reset_audio_out`); `OutputTransportMessageFrame`/`...UrgentFrame` ⇒ `json.dumps(frame.message)`; altro ⇒ `None`.
  - `deserialize`: bytes ⇒ `InputAudioRawFrame(audio, sample_rate=16000, num_channels=1)` (via `_resample_audio_in`); testo JSON valido ⇒ `InputTransportMessageFrame(message=dict)` (è il bot a decidere cosa fare di `hangup`/`mute`); JSON non valido ⇒ `None` (log warning).
- `def message_frame(msg: dict) -> OutputTransportMessageUrgentFrame` helper.

- [ ] **Step 1:** Tests: `test_audio_out_is_24k_bytes` (frame 16 kHz 20 ms ⇒ ~960 byte), `test_interruption_becomes_clear`, `test_message_roundtrip`, `test_binary_in_becomes_input_audio`, `test_bad_json_ignored`.
- [ ] **Step 2–5:** FAIL → implementa → PASS → commit `feat(backend): websocket protocol serializer`.

### Task B8: Bot vocale (Pipecat)

**Files:** Create `backend/hacall/voice.py`, `backend/hacall/bot.py`, `backend/tests/test_bot.py`, `backend/scripts/smoke_call.py`

**Interfaces:**
- Consumes: B1 `VoiceProfile`, B6 `register_ha_tools`/`ToolPolicy`/`ConfirmationGate`, B7 `HACallSerializer`/`message_frame`.
- `voice.build_llm(profile: VoiceProfile, settings: Settings, system_prompt: str) -> LLMService` — `OpenAIRealtimeLLMService(api_key=..., settings=OpenAIRealtimeLLMService.Settings(model=profile.model, system_instruction=system_prompt, session_properties=SessionProperties(audio=... voice=profile.voice, input transcription abilitata)))`. Tipo non supportato ⇒ `ValueError`.
- `bot.build_system_prompt(persona: Persona | None, title: str, context: str, states: list[dict], now: datetime) -> str` — italiano; include nome dell'AI e tono dalla persona; motivo della chiamata; stati; istruzioni: parla per prima, frasi brevi, conferma esplicita per azioni critiche, usa `end_call` quando Dario saluta.
- `bot.async def run_call(websocket: WebSocket, call: CallRecord, deps: Deps) -> str` — ritorna `end_reason`. Pipeline: `transport.input() → user_aggregator → llm → transport.output() → assistant_aggregator`, con `FastAPIWebsocketTransport(websocket, FastAPIWebsocketParams(audio_in_enabled=True, audio_out_enabled=True, serializer=HACallSerializer(...)))`, `LLMContextAggregatorPair(context, user_params=LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer()))`.
  - All'avvio: invia `ready`; mette in coda la richiesta di prima risposta (l'AI parla per prima).
  - `user_aggregator` `on_user_turn_message_added` ⇒ `gate.on_user_turn(text)`, `store.add_transcript`, frame `transcript` role user final.
  - `assistant_aggregator` `on_assistant_turn_stopped` ⇒ transcript assistant.
  - `InputTransportMessageFrame` `hangup` ⇒ fine con reason dell'app; `mute` ⇒ ignora l'audio in ingresso finché muted.
  - `on_client_disconnected` senza hangup ⇒ reason `dropped`.
  - Errore avvio LLM (connessione/401/429) ⇒ invia `hangup` reason `ai_unavailable`, reason `failed`.
  - `end_call` tool ⇒ invia `hangup` reason `completed` dopo l'ultima frase.
- `Deps` dataclass: `settings, store, ha, pusher` (+ `llm_factory: Callable = voice.build_llm`, iniettabile nei test).

- [ ] **Step 1:** Tests con `llm_factory` che restituisce un `FrameProcessor` finto (solo test) che emette testo/funzioni scriptate; client WS via `fastapi.testclient`:
  - `test_system_prompt_contains_persona_and_context`
  - `test_ready_sent_first`
  - `test_user_turn_feeds_gate_and_transcript`
  - `test_hangup_from_app_ends_with_reason`
  - `test_bot_start_failure_hangs_up` (factory solleva ⇒ messaggio `hangup` `ai_unavailable`, return `"failed"`)
- [ ] **Step 2–4:** FAIL → implementa → PASS.
- [ ] **Step 5:** `scripts/smoke_call.py --url ws://localhost:8000 --call-id ... --token ... --wav in.wav --out out.wav`: invia un WAV 16 kHz a tempo reale, salva l'audio ricevuto e stampa i messaggi JSON con timestamp (serve per la prova manuale e per la Fase 6). Nessun test automatico.
- [ ] **Step 6:** Commit `feat(backend): pipecat call bot with openai realtime`.

### Task B9: CallService e API

**Files:** Create `backend/hacall/calls.py`, `backend/hacall/api.py`, `backend/hacall/main.py`, `backend/tests/test_api.py`

**Interfaces:**
- `class CallService`: `__init__(deps)`; `async def start_call(title: str, context: str, entities: list[str], allowed_actions: list[AllowedAction], persona_id: str|None, voice_profile: str|None, level: str = "urgente") -> str` (crea record `ringing`, token, push a tutti i token; drop token invalidi; nessun token registrato ⇒ `RuntimeError("no_device")`; schedula timeout 60 s ⇒ `no_answer`); `async def handle_ws(websocket, call_id, token)`. Profilo voce: parametro esplicito, altrimenti `persona.voice_profile`, altrimenti `default_voice_profile`. Una sola chiamata attiva: se ce n'è una `ringing/active` ⇒ `RuntimeError("busy")` (in Fase 3 diventa accodamento).
- Fine chiamata ⇒ `update_call(status, ended_at, end_reason)` + `ha.fire_event("ha_voice_call_ended", {"call_id","title","status","summary": ultime 5 righe trascrizione})`.
- `api.create_app(deps) -> FastAPI` con lifespan che avvia/ferma `HAClient` e `Store`. Endpoint:
  - `POST /api/pair {code, device_name}` → `{device_key}` (401 / 429).
  - `PUT /api/device/fcm-token {token}` → 204.
  - `PUT /api/personas [Persona...]` (senza immagini) → 204.
  - `GET /api/voice-profiles` → `[{name,type,model,voice}]`, `default`.
  - `POST /api/calls/test {persona_id?, voice_profile?}` → `{call_id}` (409 `busy`, 409 `no_device`). Titolo "Chiamata di prova", contesto: "Chiamata di prova richiesta da Dario.", nessuna azione consentita oltre `settings.allowed_services`.
  - `GET /api/calls?limit=&offset=` · `GET /api/calls/{id}` (con trascrizione e azioni).
  - `GET /health` (senza auth) → `{"ok":true,"ha_connected":bool}`.
  - `WS /ws/call/{call_id}?token=` → token non valido ⇒ close 4401 prima di `accept`-pipeline; call non `ringing` ⇒ 4409.

- [ ] **Step 1:** Tests (FakeHA, FakePusher, llm finto da B8):
  - `test_pair_and_auth_required`, `test_test_call_sends_push_with_payload_keys`, `test_no_device_409`, `test_busy_409`
  - `test_ws_rejects_reused_token`, `test_ws_rejects_token_of_other_call`
  - `test_ws_drop_marks_call_dropped`
  - `test_no_answer_after_timeout` (timeout iniettabile, 0.1 s nei test)
  - `test_call_end_fires_ha_event`
  - `test_history_contains_transcript`
- [ ] **Step 2–4:** FAIL → implementa → PASS.
- [ ] **Step 5:** Commit `feat(backend): call service and api`.

### Task B10: Pacchetto add-on e documentazione di installazione

**Files:** Modify `backend/Dockerfile`, `backend/config.yaml`, `backend/run.sh`; Create `backend/build.yaml`, `README.md`

- `config.yaml`: `version: "0.2.0"`, `arch: [amd64, aarch64]`, `ports: {8000/tcp: 8000}`, `homeassistant_api: true`, `map: [addon_config:rw]`, options/schema per i campi di `Settings` (`voice_profiles` come lista di oggetti `{name: str, type: list(openai_realtime), model: str, voice: str}`; segreti `password`). Niente `webui`.
- `build.yaml`: `build_from` → `python:3.12-slim-bookworm` per entrambe le arch.
- `Dockerfile`: installa `backend` con pip, `CMD ["/run.sh"]`; `run.sh`: `exec uvicorn hacall.main:app --host 0.0.0.0 --port 8000`.
- `README.md`: installazione add-on locale (copiare `backend/` in `/addons/ha_voice_call`), opzioni, Firebase (service account in `/addon_config/<slug>/firebase.json`), hostname cloudflared, pairing dell'app, prova.
- [ ] **Step 1:** `docker build -t hacall backend` (se Docker disponibile) e `docker run --rm hacall python -c "import hacall.main"` → exit 0. Se Docker non c'è: `uv run python -c "import hacall.main"` e annotarlo nel report.
- [ ] **Step 2:** Commit `build: home assistant add-on packaging and install docs`.

---

## Android

### Task A1: Firebase e API backend + pairing

**Files:** Modify `android/build.gradle.kts`, `android/app/build.gradle.kts`, `ui/settings/SettingsScreen.kt`, `ui/settings/SettingsViewModel.kt`, `data/preferences/UserPreferences.kt`, `service/HAFirebaseMessagingService.kt` (`onNewToken`); Create `network/BackendApi.kt`, test `BackendApiTest.kt` (MockWebServer)

**Interfaces:**
- Plugin `com.google.gms.google-services` applicato **solo se** `app/google-services.json` esiste (altrimenti build ok con warning), così la build non si rompe prima che Dario crei il progetto Firebase.
- `class BackendApi(baseUrl: String, deviceKey: String?, client: OkHttpClient)`: `suspend fun pair(code: String, deviceName: String): String`; `suspend fun putFcmToken(token: String)`; `suspend fun putPersonas(list: List<PersonaDto>)`; `suspend fun voiceProfiles(): VoiceProfilesDto`; `suspend fun testCall(personaId: String?, voiceProfile: String?): String`; `suspend fun calls(limit: Int, offset: Int): List<CallDto>`; `suspend fun call(id: String): CallDetailDto`. Errori ⇒ `BackendException(code: Int, detail: String)`.
- `UserPreferences`: `backendUrl`, `deviceKey` (EncryptedSharedPreferences), `defaultVoiceProfile`.
- Settings: campi URL (default `https://call.casadario.ovh`) + codice pairing + pulsante "Associa"; dopo il pairing invia subito il token FCM; selettore profilo voce; pulsante "Chiamata di prova".

- [ ] **Step 1:** Tests `BackendApiTest`: `pairSendsCodeAndReturnsKey`, `authHeaderSent`, `errorMapsToBackendException`.
- [ ] **Step 2:** `cd android && ./gradlew.bat testDebugUnitTest --tests "*BackendApiTest"` → FAIL. **Step 3:** implementa. **Step 4:** PASS + `./gradlew.bat assembleDebug` ok.
- [ ] **Step 5:** Commit `feat(android): backend api, pairing, conditional firebase`.

### Task A2: Push → squillo

**Files:** Modify `service/HAFirebaseMessagingService.kt`, `service/HACallConnectionService.kt`, `service/HACallConnection.kt`, `service/CallNotificationManager.kt`; Test `FcmPayloadTest.kt` (rinomina/riscrive `FCMPayloadParserTest.kt`)

**Interfaces:**
- `data class IncomingCall(callId, callToken, title, personaId: String?, level, ts: Long)`; `fun parseIncomingCall(data: Map<String,String>, now: Long, seen: RecentCallIds): IncomingCall?` — scarta `type` diverso, campi mancanti, `now - ts > 45_000`, `callId` già visto (LRU 50).
- Extras Telecom portano `callToken` e `personaId`. Fallback senza `MANAGE_OWN_CALLS` resta la notifica full-screen.
- Notifica squillo: `NotificationCompat.CallStyle.forIncomingCall` con `Person` (nome + icona della persona, A5), suoneria della persona (A5; default suoneria di sistema).

- [ ] **Step 1:** Tests: `validPayloadParsed`, `staleCallIgnored`, `duplicateCallIdIgnored`, `missingTokenIgnored`.
- [ ] **Step 2–4:** FAIL → implementa → PASS.
- [ ] **Step 5:** Commit `feat(android): incoming call from fcm with token and persona`.

### Task A3: CallAudioEngine e protocollo

**Files:** Create `network/CallProtocol.kt`, `audio/CallAudioEngine.kt`; Rewrite `network/WebSocketCallClient.kt`, `network/models/CallMessages.kt`; Modify `audio/AudioRecorder.kt`, `audio/AudioTrackPlayer.kt`, `service/HACallConnection.kt`; Tests `CallProtocolTest.kt`, `CallAudioEngineTest.kt` (riscrive `WebSocketCallClientTest.kt`)

**Interfaces:**
- `sealed interface ServerMsg { Ready(inRate, outRate) ; Transcript(role, text, final) ; Action(status, service, entityId, message) ; Clear ; Hangup(reason) }`; `fun parseServerMsg(json: String): ServerMsg?`; `fun hangupMsg(reason: String): String`; `fun muteMsg(muted: Boolean): String`.
- `class CallAudioEngine(scope, wsFactory: (url) -> CallSocket, recorder: PcmSource, player: PcmSink)`: `fun start(baseUrl: String, callId: String, token: String)`; `fun setMuted(b: Boolean)`; `fun hangup(reason: String)`; `val events: SharedFlow<ServerMsg>`; `val ended: StateFlow<String?>` (reason). `PcmSource`/`PcmSink`/`CallSocket` interfacce per test.
  - `AudioRecorder`: `MediaRecorder.AudioSource.VOICE_COMMUNICATION`, 16 kHz mono 16 bit, frame 20 ms (640 byte), `AcousticEchoCanceler`/`NoiseSuppressor` se `isAvailable()`.
  - `AudioTrackPlayer`: `USAGE_VOICE_COMMUNICATION`, 24 kHz, `MODE_STREAM`; `clear()` = `pause(); flush(); play()`.
  - `Clear` ⇒ `player.clear()`; `Hangup` o socket failure ⇒ `ended` + stop audio.
- `HACallConnection.onAnswer()` avvia un foreground service (`foregroundServiceType="phoneCall|microphone"`) che possiede l'engine; `onDisconnect` ⇒ `engine.hangup("user")`; engine `ended` ⇒ `setDisconnected(...)` + `destroy()`. Mute da Telecom (`onCallAudioStateChanged`) ⇒ `setMuted`. Timer 45 s in squillo ⇒ `POST /api/calls/{id}/decline` `{"reason":"no_answer"}` (REST, niente WS) + `setDisconnected(MISSED)`.

- [ ] **Step 1:** Tests: `parsesAllServerMessages`, `unknownTypeIgnored`, `audioFramesSentAs640Bytes`, `clearFlushesPlayer`, `mutedStopsUplink`, `socketFailureEndsCall`, `hangupFromServerEndsCall`.
- [ ] **Step 2–4:** FAIL → implementa → PASS; `assembleDebug` ok.
- [ ] **Step 5:** Commit `feat(android): real-time call audio engine`.

### Task A4: Schermata chiamata collegata

**Files:** Modify `ui/call/ActiveCallViewModel.kt`, `ui/call/ActiveCallScreen.kt`, `ui/call/ActiveCallActivity.kt`; Test `ActiveCallViewModelTest.kt` (riscritto)

- ViewModel osserva `CallAudioEngine.events`/`ended` (via `HACallConnectionManager`), rimuove l'animazione finta, la conferma locale finta (`confirmProposedAction`) e la persistenza Room delle chiamate (la cronologia è sul backend). Mostra trascrizioni, azioni (`needs_confirmation` ⇒ banner "L'assistente attende la tua conferma a voce"), nome/foto persona, motivo della fine (`ai_unavailable` ⇒ "Assistente non disponibile", `dropped` ⇒ "Chiamata interrotta"). Ampiezza dalla RMS reale del player/recorder.
- [ ] **Step 1:** Tests: `transcriptsAppended`, `actionNeedsConfirmationShowsBanner`, `endedReasonMappedToMessage`.
- [ ] **Step 2–5:** FAIL → implementa → PASS → commit `feat(android): live call screen bound to engine`.

### Task A5: Persone (personalizzazione chiamante)

**Files:** Create `data/persona/PersonaEntity.kt`, `data/persona/PersonaDao.kt`, `ui/personas/PersonasScreen.kt`, `ui/personas/PersonaEditScreen.kt`, `ui/personas/PersonasViewModel.kt`; Modify `data/local/AppDatabase.kt` (versione +1, migrazione distruttiva consentita: app mai rilasciata), `ui/navigation/*`; Test `PersonasViewModelTest.kt`

**Interfaces:**
- `PersonaEntity(id: String (UUID), name: String, aiName: String, tone: String /*informale|formale*/, voiceProfile: String?, imagePath: String?, ringtoneUri: String?, urgentRingtoneUri: String?, vibrate: Boolean, isDefault: Boolean)`.
- Immagine: Photo Picker (`PickVisualMedia`) o fotocamera, ritaglio quadrato centrale, salvata come `filesDir/personas/<id>.jpg` 512×512; suoneria con `RingtoneManager.ACTION_RINGTONE_PICKER`.
- Ogni salvataggio ⇒ `BackendApi.putPersonas` (solo `id,name,aiName,tone,voiceProfile,isDefault`). Esattamente una predefinita; alla prima apertura si crea "Casa" predefinita.
- `PersonaRepository.forCall(personaId: String?): PersonaEntity` (id sconosciuto ⇒ predefinita) usato da A2/A4.
- [ ] **Step 1:** Tests: `firstLaunchCreatesDefault`, `settingDefaultUnsetsOthers`, `saveSyncsWithoutImage`, `unknownIdFallsBackToDefault`.
- [ ] **Step 2–5:** FAIL → implementa → PASS → commit `feat(android): caller personas with image and ringtone`.

### Task A6: Pulizia app

**Files:** Delete trigger/actions UI legacy che parla con API non più esistenti (`ui/triggers/*`, `ui/actions/*`, `data/local/dao/TriggerDao.kt`, `ActionDao.kt`, entità relative, i loro test); Modify `ui/home/*` (stato associazione, ultima chiamata, pulsante prova), `ui/history/*` (legge `BackendApi.calls/call`).
- [ ] **Step 1:** Tests `HomeViewModelTest`, `CallHistoryViewModelTest` riscritti su `BackendApi` finto: `showsPairedState`, `historyLoadsFromBackend`.
- [ ] **Step 2:** `./gradlew.bat testDebugUnitTest assembleDebug` → tutto verde.
- [ ] **Step 3:** Commit `refactor(android): remove legacy trigger ui, history from backend`.

---

## Task F: Prova finale Fase 1 (manuale, con Dario)

- [ ] Backend: `cd backend && uv run pytest -q` → tutto verde. Android: `./gradlew.bat testDebugUnitTest assembleDebug` → verde.
- [ ] Locale: avvia backend con `HA_URL`/`HA_TOKEN` e chiave OpenAI; `scripts/smoke_call.py` con un WAV "Ciao, chi sei?" → l'AI risponde in audio, transcript stampati.
- [ ] Con Dario: add-on installato, `call.casadario.ovh` attivo, app associata, persona con foto. Criteri §9 fase 1: squillo a schermo bloccato su 4G; l'AI parla entro 2 s dalla risposta; interromperla funziona; nessuna eco in vivavoce; "spegni il clima" (servizio in `allowed_services`) esegue; un'azione critica chiede conferma e senza "sì" non parte.
