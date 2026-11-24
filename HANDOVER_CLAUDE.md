# HA Voice Call — Handover Document for Claude

> **Project Name**: HA Voice Call (Home Assistant Bi-Directional AI Voice Assistant)  
> **Repository Root**: `C:\Progetti\Call`  
> **Date**: 23 Novembre 2026  
> **Target Device**: Xiaomi 15T Pro (Android 14 / HyperOS)  
> **Target Environment**: Home Assistant OS (Supervisor Add-on) / Docker Container  

---

## 1. Executive Summary & System Mission

**HA Voice Call** is an end-to-end ambient intelligence platform that connects **Home Assistant (HA)** to an Android smartphone via bi-directional, real-time voice calls powered by advanced LLMs (Google Gemini 2.0 Flash / Pro, Anthropic Claude 3.5 Sonnet, OpenAI GPT-4o, or Local LLMs via Ollama/vLLM).

Instead of passive smartphone push notifications that get ignored, HA Voice Call actively **rings Dario's phone like a standard incoming cellular/VoIP call** when high-priority smart home events occur. When Dario answers, the system initiates a low-latency, conversational voice dialogue. The AI explains the home situation, listens to Dario's spoken response, asks for verbal confirmation if the action is safety-critical, and executes Home Assistant services in real-time.

---

## 2. Architecture & System Flow

```mermaid
sequenceDiagram
    autonumber
    participant HA as Home Assistant Core
    participant BE as FastAPI Backend / TriggerEngine
    participant FCM as Firebase Cloud Messaging
    participant AND as Android App (Xiaomi 15T Pro)
    participant AI as AI Engine (Gemini / Claude / GPT-4o)

    Note over HA,BE: Event Monitoring
    HA->>BE: State change event (e.g., person.dario leaves home & climate is ON)
    BE->>BE: TriggerEngine evaluates state machine & cooldowns
    BE->>FCM: High-priority data push (priority: high, call_id, prompt)
    FCM->>AND: FCM Push wakes device in background
    AND->>AND: Telecom ConnectionService registers incoming call UI
    Note over AND: Phone rings full-screen with native VoIP UI
    AND-->>Dario: User answers call
    AND->>BE: WebSocket connect: /api/call/ws/{call_id}
    BE->>AND: Handshake ack: call_ready
    BE->>AI: Session initialization with Home context & system prompt
    AI-->>BE: Initial spoken prompt
    BE-->>AND: Audio stream (16kHz PCM / Opus)
    Note over AND,Dario: Bi-directional Voice Conversation
    AND->>BE: User microphone stream (PCM chunks) + Transcriptions
    BE->>AI: User intent parsing & action determination
    AI->>BE: Tool Call: climate.turn_off(entity_id="climate.salotto_gree_ac")
    BE->>AND: action_proposed event (requires_confirmation=false)
    BE->>HA: Service call: climate.turn_off
    HA-->>BE: Success
    BE-->>AND: action_executed + Voice confirmation: "Ho spento il clima del salotto."
    AND->>BE: Call termination (user hangup / conversation complete)
    BE->>BE: Persist call history & metrics
```

---

## 3. Repository Directory Structure

```
C:\Progetti\Call\
├── backend/                        # FastAPI Python 3.11+ Backend & HA Engine
│   ├── app/
│   │   ├── main.py                 # FastAPI application, CORS, lifecycle, routes
│   │   ├── config.py               # Pydantic Settings, env variables, secrets
│   │   ├── api/                    # REST and WebSocket endpoints
│   │   │   ├── call_ws.py          # WebSocket audio & JSON streaming handler
│   │   │   ├── triggers_api.py     # CRUD & manual test fire endpoints
│   │   │   ├── actions_api.py      # HA service proxy & verification
│   │   │   └── history_api.py      # Call logs & metrics endpoints
│   │   ├── core/
│   │   │   ├── ha_client.py        # Async WebSocket & REST client for Home Assistant
│   │   │   ├── trigger_engine.py   # State machine, conditions, debounce & cooldowns
│   │   │   ├── action_executor.py  # Safety classification & HA service executor
│   │   │   ├── fcm_sender.py       # Firebase Cloud Messaging VoIP push dispatcher
│   │   │   └── prompts.py          # Dynamic Italian prompt generator with home context
│   │   ├── engine/
│   │   │   ├── audio_pipeline.py   # Audio chunking, resampling, Opus/PCM codecs
│   │   │   └── llm_orchestrator.py # Gemini, Claude, OpenAI, Local LLM connectors
│   │   └── models/                 # Pydantic schemas for events, calls, rules
│   ├── config/
│   │   └── dario_triggers.json     # Dario's 8 preconfigured home triggers
│   └── tests/                      # 134 Unit Tests (100% passing)
│
├── e2e_tests/                      # 147 E2E Integration Tests (Tiers 1 to 5)
│   ├── conftest.py                 # Mock HA server, Mock FCM receiver, Uvicorn harness
│   ├── pytest.ini                  # Asyncio session-scoped event loop configuration
│   ├── tier1_ha_connection/        # HA auth, WebSocket reconnection, state cache
│   ├── tier2_trigger_engine/       # Condition evaluation, cooldowns, Dario 8 rules
│   ├── tier3_fcm_dispatch/         # VoIP payload serialization, priority delivery
│   ├── tier4_call_pipeline/        # WebSocket streaming, PCM chunking, audio frames
│   └── tier5_verbal_actions/       # Spoken confirmations, safety gating, rollback
│
└── android/                        # Native Android App (Kotlin 1.9.22 / Compose / Material3)
    ├── app/
    │   ├── build.gradle.kts        # Jetpack Compose, Hilt, Room, Retrofit, Telecom, Robolectric
    │   └── src/
    │       ├── main/
    │       │   ├── AndroidManifest.xml # Permissions, VoIP ConnectionService, FCM Service
    │       │   └── java/com/dario/hacall/
    │       │       ├── HACallApp.kt        # Application class, Room DB & settings init
    │       │       ├── audio/              # AudioRecord, AudioTrack, Visualizer
    │       │       ├── data/               # Room DB (CallHistory, Actions), EncryptedPrefs
    │       │       ├── network/            # OkHttp WebSocket client, JSON models
    │       │       ├── service/            # HACallConnectionService, ConnectionManager, FCM
    │       │       └── ui/                 # Screens: Home, Call, Triggers, Actions, History, Settings
    │       └── test/                       # 11 Unit/Robolectric test suites
    └── build.gradle.kts
```

---

## 4. Dario's 8 Pre-Configured Triggers Catalog

Located in [dario_triggers.json](file:///C:/Progetti/Call/backend/config/dario_triggers.json):

| ID | Title | Target Entity | Trigger Condition | Voice Prompt (Italian) | Safety Level |
|---|---|---|---|---|---|
| `trg_01_clima_uscita` | Clima acceso fuori casa | `person.dario` | State != `home` AND `climate.salotto_gree_ac` == `cool`/`heat` | *"Dario, sei uscito di casa ma il climatizzatore del salotto è ancora acceso. Vuoi che lo spenga?"* | Standard (Auto-execute on yes) |
| `trg_02_finestra_clima` | Finestra aperta con clima | `binary_sensor.finestra_camera` | State == `on` (> 3 min) AND `climate.camera_da_letto` != `off` | *"Hai aperto la finestra della camera ma il clima è acceso. Vuoi spegnere il clima o chiudere la finestra?"* | Standard |
| `trg_03_ferro_forno` | Elettrodomestico dimenticato | `sensor.presa_ferro_stiro_power` | Power > 100W for > 30 min AND `person.dario` != `home` | *"Attenzione Dario: il ferro da stiro sembra acceso e non risulti in casa. Vuoi staccare la presa smart?"* | Critical (Requires explicit confirm) |
| `trg_04_pioggia_finestre` | Pioggia con finestre aperte | `weather.casa` | Forecast contains `rain` AND any `binary_sensor.finestra_*` == `on` | *"Dario, sta per piovere e risultano finestre aperte in camera e cucina. Vuoi che abbassi le tapparelle?"* | Standard |
| `trg_05_cancello_aperto` | Cancello aperto dimenticato | `binary_sensor.cancello_carrabile` | State == `on` for > 5 min | *"Il cancello carrabile è aperto da oltre 5 minuti. Vuoi che provveda a chiuderlo?"* | Standard |
| `trg_06_lavatrice_fine` | Lavatrice completata | `sensor.lavatrice_power` | Power drops < 3W after > 200W cycle | *"La lavatrice ha terminato il lavaggio. Ti ricordo di svuotare il cestello."* | Low (Informational) |
| `trg_07_allagamento` | Sensore perdita acqua | `binary_sensor.flood_cucina` | State == `on` | *"Allarme allagamento rilevato in cucina! Ho già chiuso l'elettrovalvola generale dell'acqua."* | Emergency |
| `trg_08_intrusione_notturna`| Allarme intrusione | `alarm_control_panel.alarmo` | State == `triggered` | *"Attenzione! Allarme intrusione scattato al piano terra. Vuoi che chiami i soccorsi o disarmi?"* | Emergency |

---

## 5. Test Suite Certification Matrix

| Test Suite | Path | Tests Count | Status | Execution Duration |
|---|---|---|---|---|
| **Backend Unit Tests** | `backend/tests/` | **134** | **100% PASSED** | ~9.28s |
| **E2E Integration Tier 1** (HA Connection) | `e2e_tests/tier1_ha_connection/` | **28** | **100% PASSED** | ~2.10s |
| **E2E Integration Tier 2** (Trigger Engine) | `e2e_tests/tier2_trigger_engine/` | **34** | **100% PASSED** | ~3.45s |
| **E2E Integration Tier 3** (FCM Dispatch) | `e2e_tests/tier3_fcm_dispatch/` | **26** | **100% PASSED** | ~2.20s |
| **E2E Integration Tier 4** (Call Pipeline) | `e2e_tests/tier4_call_pipeline/` | **31** | **100% PASSED** | ~2.65s |
| **E2E Integration Tier 5** (Verbal Actions) | `e2e_tests/tier5_verbal_actions/` | **28** | **100% PASSED** | ~2.13s |
| **Total Python Test Suite** | Full backend + E2E | **281 / 281** | **100% PASSED** | ~21.8s |
| **Android Unit Suite** | `android/app/src/test/` | **58 / 58** | **100% PASSED** | ~1m 27s |
| **Full Project Test Total** | Python + Android | **339 / 339** | **100% PASSED** | Complete Suite |

---

## 6. Xiaomi 15T Pro (HyperOS / Android 14) Deployment Guide

The compiled debug APK is ready for deployment:
- **APK Location**: [app-debug.apk](file:///C:/Progetti/Call/android/app/build/outputs/apk/debug/app-debug.apk) (19.2 MB)

The Xiaomi 15T Pro runs Xiaomi HyperOS. In addition to standard Android permissions, the following specific OS optimizations must be enabled in settings:

1. **Autostart Permission (Avvio automatico)**:
   - Navigate to `Settings` -> `Apps` -> `Permissions` -> `Autostart` -> Enable `HA Voice Call`.
2. **Battery Saver Exemption (Nessuna restrizione risparmio energetico)**:
   - Navigate to `Settings` -> `Apps` -> `Manage Apps` -> `HA Voice Call` -> `Battery saver` -> Set to **No restrictions**.
3. **Lockscreen Display & Popup Permissions (Notifiche schermata di blocco)**:
   - In app settings, enable **Display on Lock screen** and **Show floating windows**.
4. **Telecom Phone Account Registration**:
   - The app registers `HACallConnectionService` as an enabled `PhoneAccount`. The user must accept the system prompt allowing the app to manage VoIP calls.

---

## 7. How to Run & Verify

### Running Backend Tests
```powershell
cd C:\Progetti\Call
python -m pytest backend/tests/ -v
```

### Running Full E2E Integration Suite
```powershell
cd C:\Progetti\Call
python -m pytest e2e_tests/ -v
```

### Running Backend Server
```powershell
cd C:\Progetti\Call\backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Building Android APK
```powershell
cd C:\Progetti\Call\android
.\gradlew.bat assembleDebug
```
The output debug APK will be located at:
`C:\Progetti\Call\android\app\build\outputs\apk\debug\app-debug.apk`

---

## 8. Handover Checklist for Claude

When continuing work on this codebase, Claude should note:
- [x] **HA Client**: Supports both WebSocket push subscriptions (`get_states`, `subscribe_events`) and REST fallback (`/api/states`, `/api/services`).
- [x] **Trigger Engine**: Supports deadband duration (`for_seconds`), hysteresis, rate limiting, and minimum cooldown between successive calls (default 300s).
- [x] **Safety Classification**: Critical services (`alarm_control_panel`, `lock`, `cover`) mandate affirmative Italian voice confirmation ("Sì, procedi", "Confermo").
- [x] **Pytest Loop Scoping**: In `e2e_tests/pytest.ini`, both `asyncio_default_fixture_loop_scope = session` and `asyncio_default_test_loop_scope = session` must remain enabled.
- [x] **MockFCMReceiver**: Always clear/pop received messages between test cases to prevent message priority leaks.
- [x] **Android Coroutine Tests**: In ViewModels with animation or polling loops (`ActiveCallViewModel`), ensure `endCall()` or `job.cancel()` is called at the end of tests to prevent unconfined test scheduler hangs.
