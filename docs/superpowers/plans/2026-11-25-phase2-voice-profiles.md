# Fase 2 — Profili voce (Gemini Live + qualunque sistema) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dario usa **Gemini Live gratuito** come profilo predefinito e può configurare, solo da opzioni add-on, qualunque altro sistema: OpenAI Realtime, Gemini Live, oppure una pipeline a pezzi STT + LLM + TTS (cloud o locale, incluso qualsiasi endpoint compatibile OpenAI come Ollama/OpenRouter/Groq).

**Architecture:** `voice.py` diventa una factory che da un `VoiceProfile` produce un `VoiceStack` (servizio realtime unico, oppure terna stt/llm/tts). `bot.py` assembla la pipeline in base al tipo. La conferma vocale delle azioni critiche resta indipendente dal provider: per OpenAI Realtime resta il ledger per `item_id` (Fase 1); per Gemini Live e pipeline a pezzi un **ConfirmationTranscriber** trascrive *one-shot* l'audio esatto del primo turno utente dopo la richiesta (attribuzione certa, nessuna dipendenza dai tempi delle trascrizioni del provider). Profilo di riserva se il principale non parte.

**Tech Stack:** Pipecat 1.17.0 (extras aggiuntivi: `google`, `deepgram`, `elevenlabs`, `anthropic`), FastAPI, pytest.

**Spec:** `docs/superpowers/specs/2026-11-24-ha-voice-call-design.md` §5.3, §7, §9 fase 2. Follow-up Fase 1: `docs/superpowers/plans/2026-11-24-phase1-followups.md`.

## Global Constraints

- Tutti i vincoli della Fase 1 restano validi (protocollo WS, push, sicurezza, `parse_confirmation_intent` severo, fail-closed).
- Tipi profilo: `openai_realtime`, `gemini_live`, `cascaded`. Tipo sconosciuto ⇒ `ValueError` all'avvio dell'add-on (non alla chiamata).
- Default nuova installazione: un profilo `gemini` di tipo `gemini_live` e `default_voice_profile: gemini`. Le installazioni esistenti con profili OpenAI continuano a funzionare senza modifiche.
- Chiavi API solo nelle opzioni add-on, mai inviate all'app né loggate: `openai_api_key`, `google_api_key`, `anthropic_api_key`, `deepgram_api_key`, `elevenlabs_api_key` (tutte opzionali), più per profilo `llm_api_key`/`llm_base_url` opzionali per endpoint compatibili OpenAI.
- Validazione all'avvio: ogni profilo deve avere le chiavi richieste dai suoi componenti; altrimenti log di errore chiaro e il profilo è marcato non disponibile (l'add-on parte comunque; `GET /api/voice-profiles` mostra `"available": false` e `"error"`).
- Gate conferma per `gemini_live`/`cascaded`: trascrizione one-shot dell'audio del primo turno utente il cui **inizio parlato (VAD locale)** è successivo alla richiesta; timeout gate per questi tipi **6.0 s** (trascrizione inclusa); qualunque errore/timeout del transcriber ⇒ non confermato.
- Profilo di riserva `fallback_voice_profile` (opzionale): se il profilo scelto fallisce all'avvio della chiamata (eccezione factory/connessione o ready timeout), un solo tentativo con il riserva; registrare in cronologia il profilo effettivo usato.
- Nessuna modifica all'app Android richiesta, salvo mostrare profili non disponibili come disabilitati (Task V5).

## Review Focus

1. Gemini Live gratuito che rifiuta per quota o sessioni concorrenti ⇒ la chiamata non resta muta: riserva se configurato, altrimenti `hangup ai_unavailable`. Test: `test_gemini_quota_error_uses_fallback`, `test_no_fallback_hangs_up_ai_unavailable` (V4).
2. Trascrizione tardiva o spezzata di Gemini del comando ("apri il garage") non deve mai confermare: il gate non usa le trascrizioni del provider. Test: `test_gemini_provider_transcript_never_reaches_gate` (V2).
3. Il transcriber one-shot riceve solo l'audio del turno giusto, mai quello pre-richiesta. Test: `test_confirmation_audio_is_first_turn_after_request` (V2).
4. Profilo `cascaded` con endpoint locale (Ollama) irraggiungibile ⇒ errore all'avvio chiamata, riserva/hangup come sopra. Test: `test_cascaded_llm_unreachable_fails_fast` (V3).
5. Opzioni add-on con chiave mancante per un profilo ⇒ add-on parte, profilo marcato non disponibile, l'app non può sceglierlo. Test: `test_profile_missing_key_marked_unavailable` (V1).

---

## Task V1: Settings, profili e opzioni add-on

**Files:** Modify `backend/hacall/settings.py`, `backend/config.yaml`, `backend/pyproject.toml` (+ `uv.lock`), `backend/hacall/api.py` (voice-profiles), `README.md`; Tests `backend/tests/test_settings.py`, `backend/tests/test_api.py`

**Interfaces:**
- `VoiceProfile`: `name`, `type: Literal["openai_realtime","gemini_live","cascaded"]`, `model: str | None`, `voice: str | None`, e per `cascaded`: `stt: Literal["deepgram","openai","google"] | None`, `stt_model: str | None`, `llm: Literal["openai_compatible","anthropic","google"] | None`, `llm_model: str | None`, `llm_base_url: str | None`, `llm_api_key: str | None`, `tts: Literal["elevenlabs","openai","google","piper"] | None`, `tts_voice: str | None`, `tts_base_url: str | None` (Piper HTTP), `language: str = "it"`.
- `Settings`: + `google_api_key`, `anthropic_api_key`, `deepgram_api_key`, `elevenlabs_api_key`, `fallback_voice_profile: str | None`.
- `def profile_problems(settings: Settings, p: VoiceProfile) -> list[str]` — chiavi/campi mancanti (es. `"google_api_key mancante"`, `"cascaded richiede stt, llm, tts"`). Pure.
- `GET /api/voice-profiles` → `{"profiles":[{name,type,model,voice,available:bool,error:str|null}],"default":str}` (campi extra ignorabili dall'app).
- Default `config.yaml`: profilo `gemini` (`gemini_live`, model vuoto = default Pipecat, voice `Puck`) + esempio commentato nel README per OpenAI e per cascaded Ollama + Piper.
- pyproject: `pipecat-ai[openai,google,deepgram,elevenlabs,anthropic,silero,websocket]==1.17.0`.

- [ ] Tests: `test_gemini_default_profile`, `test_profile_missing_key_marked_unavailable`, `test_cascaded_requires_all_components`, `test_unknown_type_rejected`, `test_existing_openai_options_still_load`, `test_voice_profiles_reports_availability`, `test_fallback_must_exist_if_set`.
- [ ] FAIL → implement → PASS (`cd backend && uv run -p 3.12 pytest -q`).
- [ ] README: sezione "Scegliere la voce" (Gemini gratuito: come ottenere `google_api_key` da AI Studio; avviso che sul piano gratuito Google può usare i dati; esempi OpenAI, cascaded Ollama+Piper, OpenRouter).
- [ ] Commit `feat(backend): multi-provider voice profiles in settings`.

## Task V2: Gemini Live + ConfirmationTranscriber

**Files:** Modify `backend/hacall/voice.py`, `backend/hacall/bot.py`, `backend/hacall/tools.py` (solo se serve un hook), Create `backend/hacall/confirm_audio.py`; Tests `backend/tests/test_voice.py`, `backend/tests/test_confirm_audio.py`, `backend/tests/test_bot.py`

**Interfaces:**
- `voice.build_stack(profile, settings, system_prompt) -> VoiceStack` dove `VoiceStack = Realtime(llm) | Cascaded(stt, llm, tts)` e `VoiceStack.kind`. `build_llm` resta per compatibilità o viene sostituita ovunque (aggiornare test).
- Gemini Live: `GeminiLiveLLMService` con `api_key=settings.google_api_key`, voce/modello dal profilo (vuoto ⇒ default Pipecat), lingua italiana, trascrizione input abilitata, **turni guidati localmente** (VAD server disabilitato, Silero locale) seguendo l'approccio dell'esempio Pipecat "realtime-gemini-live-locally-driven-turns" (verificare nel sorgente installato).
- `class ConfirmationTranscriber(Protocol): async def transcribe(pcm16_16k: bytes) -> str`. Implementazioni: `GeminiTranscriber` (generateContent audio, modello flash, prompt "Trascrivi esattamente in italiano, solo il testo"), `OpenAITranscriber` (`gpt-4o-mini-transcribe` o whisper), scelta: profilo gemini ⇒ Gemini; cascaded ⇒ secondo la chiave disponibile (google > openai > deepgram prerecorded).
- `class TurnAudioRecorder(FrameProcessor)`: dopo `_AppInput`, bufferizza `InputAudioRawFrame` tra `UserStartedSpeaking` e `UserStoppedSpeaking` locali; espone `async next_turn_after(seq) -> bytes` (primo turno il cui start seq > seq), cap 15 s audio.
- Wiring gate per `gemini_live`/`cascaded`: `ConfirmationGate` riceve testo SOLO da `transcriber.transcribe(recorder.next_turn_after(request_seq))`; le trascrizioni del provider vanno solo in UI/cronologia. Timeout 6.0 s. Ledger OpenAI invariato per `openai_realtime`.
- Ready/first-speak, mute, idle, hangup, persistenza: come Fase 1 per tutti i tipi.

- [ ] Tests: `test_build_stack_gemini`, `test_build_stack_unknown_type`, `test_confirmation_audio_is_first_turn_after_request`, `test_gemini_provider_transcript_never_reaches_gate` (trascrizione provider "sì" arriva ⇒ gate non conferma senza audio post-richiesta), `test_transcriber_error_rejects`, `test_transcriber_timeout_rejects`, `test_gemini_critical_action_confirmed_by_spoken_si` (fake transcriber ritorna "sì" per l'audio giusto ⇒ eseguito).
- [ ] FAIL → implement → PASS. Nessun test colpisce reti reali.
- [ ] Commit `feat(backend): gemini live profile with provider-independent confirmation`.

## Task V3: Pipeline a pezzi (cascaded)

**Files:** Modify `backend/hacall/voice.py`, `backend/hacall/bot.py`; Tests `backend/tests/test_voice.py`, `backend/tests/test_bot.py`

**Interfaces:**
- STT: `deepgram` (DeepgramSTTService, `language` it), `openai` (OpenAISTTService), `google` (GoogleSTTService se compatibile con api key; altrimenti escludere e documentare).
- LLM: `openai_compatible` (OpenAILLMService con `base_url`, `api_key` = `llm_api_key` o `openai_api_key`, oppure `"ollama"` placeholder se base_url locale), `anthropic` (AnthropicLLMService), `google` (GoogleLLMService).
- TTS: `elevenlabs`, `openai`, `google`, `piper` (PiperHttpTTSService con `tts_base_url`).
- Pipeline: `input → _AppInput → TurnAudioRecorder → stt → user_aggregator(vad) → llm → tts → output → assistant_aggregator`; tool HA registrati sull'LLM; interruzione (clear) funzionante.
- Avvio rapido del fallimento: prima del `ready`, verificare raggiungibilità LLM quando `base_url` è impostato (richiesta leggera con timeout 5 s); errore ⇒ eccezione come factory failure.

- [ ] Tests: `test_build_stack_cascaded_each_component` (parametrico sui provider, costruzione senza rete), `test_cascaded_pipeline_order`, `test_cascaded_llm_unreachable_fails_fast`, `test_cascaded_critical_action_uses_transcriber`.
- [ ] FAIL → implement → PASS.
- [ ] Commit `feat(backend): cascaded stt-llm-tts voice profiles`.

## Task V4: Profilo di riserva

**Files:** Modify `backend/hacall/bot.py`, `backend/hacall/calls.py`, `backend/hacall/store.py` (campo/aggiornamento `voice_profile` effettivo); Tests `backend/tests/test_bot.py`, `backend/tests/test_api.py`

- Se il profilo scelto fallisce prima del primo turno AI (factory, connessione, errore asincrono iniziale, ready timeout) e `fallback_voice_profile` è impostato, diverso e disponibile: un solo tentativo con il riserva sulla stessa WS (l'app non si accorge salvo un ritardo); `ready` inviato una sola volta. Cronologia: `voice_profile` = profilo effettivo.
- Tests: `test_gemini_quota_error_uses_fallback`, `test_no_fallback_hangs_up_ai_unavailable`, `test_fallback_used_only_once`, `test_history_records_effective_profile`.
- [ ] FAIL → implement → PASS → commit `feat(backend): fallback voice profile`.

## Task V5: App — profili non disponibili

**Files:** Modify `android/.../network/BackendApi.kt` (DTO `available`, `error` opzionali), `ui/settings/*`, `ui/personas/*` (selettori profilo); Tests relativi ViewModel.

- Profili `available=false` mostrati disabilitati con il motivo; non selezionabili come predefinito o per persona. Compatibile con backend che non invia i campi (default `available=true`).
- [ ] Tests: `unavailableProfileNotSelectable`, `missingAvailabilityFieldDefaultsTrue` → FAIL → implement → PASS (`cd android && ./gradlew.bat testDebugUnitTest assembleDebug`) → commit `feat(android): show unavailable voice profiles`.

## Task F2: Prova manuale (Dario)

- [ ] Gemini gratuito: chiamata di prova, l'AI parla per prima, interruzione, "apri la tapparella" ⇒ chiede conferma ⇒ "no" non esegue ⇒ di nuovo ⇒ "sì" esegue.
- [ ] Cambio profilo dall'app (se configurato un secondo profilo) senza riavviare l'add-on.
