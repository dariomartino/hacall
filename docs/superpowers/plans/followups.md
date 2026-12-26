# Seguiti e decisioni (Fase 1 e 2)

Raccolti dalle revisioni della Fase 1 (branch phase1-real-call). Da riprendere nelle fasi successive o dopo la prova sul telefono.

## Decisioni prese durante l'implementazione

- Ruling: execution order B1..B10, A1, A5, A2, A3, A4, A6, F — A2/A4 consume A5's PersonaRepository — cost if wrong: none, order only.
- Ruling: Task F manual steps with Dario are reported, not executed by agents — needs phone/HA — cost: phase acceptance deferred to Dario.
- Ruling: B1 minors (requires-python <3.13 per global constraints; regenerate empty pairing_code file) folded into B2 dispatch — one-line fixes, avoids extra loop — cost if wrong: none.
- Ruling: B2 minor replace_personas no-rollback (can wipe personas) folded into B3 dispatch as separate fix commit — data-loss class — cost if wrong: none.
- B4 dispatched: base 88b2caa, implementer ae539ce1ee27975b2 (sonnet). Ruling: fake_ha.py rewritten as real WS fake server — copied file was in-memory adapter, not a server — cost if wrong: none.
- Ruling: B5 minors (pytest filterwarnings for Message.token deprecation — keep token, fid is a different ID; pin all direct deps exactly to uv.lock versions per global constraint) folded into B6 dispatch as separate chore commit — cost if wrong: none.
- Ruling: scope AllowedAction match = service+entity_id, executes AllowedAction.data; global allowed_services passes model data — spec §5.4 says entries are complete calls — cost if wrong: model can't vary params for scope actions until data_schema (later phase).
- Ruling: end_call handler calls on_end immediately; B8 on_end waits for speech end — keeps tools.py free of pipeline knowledge — cost if wrong: small refactor in B8.
- Ruling: unpaired turn after any speech start = ineligible (overrides plan "none queued ⇒ starting now") — spec §7 "in dubbio si fallisce chiusi" — cost if wrong: confirmations time out if B8 misses start events; B8 must emit exactly one on_user_turn per start (incl. empty).
- Ruling: remove bare command verbs (apri/chiudi/spegni/accendi/attiva, turn on/off, open/close it) from AFFIRMATIVE_PATTERN — defense in depth so a command can never self-confirm — cost if wrong: user must say "sì"/"confermo" explicitly (acceptable; spec says explicit confirmation). Folded into B7 dispatch with flaky B4 test fix.
- Ruling: surplus OpenAI item ⇒ poison ledger (all later turns "") rather than drop — dropping could discard the real item and keep server one — cost if wrong: confirmations impossible for rest of that call (fail closed).
- Ruling: fold into B9 dispatch — (1) ready timeout 15 s ⇒ hangup ai_unavailable (avoid 5 min dead air); (2) log poison once; (3) API-level test that hangup frame reaches app before close (finish() queues then cancels).
- Ruling: new endpoint POST /api/calls/{id}/decline {reason: no_answer|rejected} (device auth) — app declines without opening a voice session (WS hangup would start OpenAI pipeline) — A2/A3 must use it instead of WS for no_answer/reject — cost if wrong: one extra endpoint.
- Ruling: end reason → status map: completed/user/timeout→completed; no_answer→no_answer; dropped→dropped; failed/error→failed; stale rows at startup → failed/restart.
- Ruling: HAAuthError at startup ⇒ degraded start (not crash) — consistent with runtime and /health ha_connected — cost if wrong: misconfig less visible (logged + health).
- Ruling: A1 keyset-file finding resolved by verification — security-crypto 1.0.0 keysets live in same prefs file (grepped classes: only *_prefs_key_keyset__/value_keyset__ aliases) — excluding device_secure.xml suffices. A1 fix round 2 re-review a5536e779f223bba2.
- Ruling: ringing-phase decline (onReject → decline "rejected"; 45 s no-answer → decline "no_answer") moved into A2 (ringing owner) via REST; A3 does NOT implement the no_answer WS hangup — consistent with B9 decline ruling.
- Fix wave DONE a5274f6,7e4514e,4329454,3df285c (backend 177, android 125). Scoped re-review a83018b5504b0e85e (opus). Ruling: C1 strict — only whole-utterance confirm words confirm; 'sì, apri il garage' asks again — fail closed per spec §7 — cost if wrong: extra confirmation round in live calls.
- Final: parked — M1 access-log filter sets record.args=None → uvicorn AccessFormatter TypeError on HTTP GET with token= (log line lost, no leak) — Ruling: real, deferred; logging-only — cost if wrong: noisy traceback in add-on log.
- Final: parked — C2 prompt_states may include non-readable allowed-service-domain entities / forbidden domains if configured — Ruling: real, deferred; operator-configured perimeter — cost if wrong: extra entity states sent to OpenAI.
- Final: parked — C1 fillers ("sì per favore", "grazie mille", "…", "-") now AMBIGUOUS — Ruling: fail-closed by design — cost if wrong: AI re-asks "Confermi?".
- Final: parked — HA friendly names unescaped in system prompt (prompt injection via entity names) — Ruling: deferred to phase 2 hardening — cost if wrong: a maliciously named entity could steer the model; gate still requires spoken sì.

## Problemi minori rimandati

- Task B3: minor (deferred): pairing limiter global — attacker can lock out pairing (shortcut comment present)
- Task B3: minor (deferred): no test documenting removed irrigation exception
- Task B3: minor (deferred): B2 Store.open executescript non-atomic on crash; is_default unique only per call
- Task B4: minor (deferred): reconnect-time HAAuthError leaves client silently dead (no exposed terminal state); start() non-auth failure retried in background silently
- Task B4: minor (deferred): get_states snapshot may overwrite newer events in tiny window; reconnect test timing margin thin; stale reader finally could mark new conn disconnected (unlikely)
- Task B6: minor (deferred): end_call on_end immediate — B8 must wait for speech end
- Task B6: minor (deferred): affirmed pending has no expiry until next request; VAD false start without transcript desyncs FIFO (fails closed) — B8 contract
- Task B6: minor (deferred): TARGET_KEYS check exact-match on operator keys; lambda noqa
- Task B7: minor (deferred): ha.py merge — removal in subscribe/get_states window leaves ghost entity; older event can overwrite newer snapshot (compare last_updated); add shortcut comment
- Task B8: minor (deferred): fake LLM uses ExternalUserTurnStrategies not local Silero path — cover in manual smoke; end_call w/o run_llm=False lets model start one more turn; flush may exceed 10 s cap; mute mid-speech holds turn open; _TranscriptTap store error raises pipeline error
- Task B8: minor (deferred): stray item before own commit could take slot (residual, readiness gate makes unlikely); readiness relies on pipecat private _api_session_ready ordering — re-verify on pipecat upgrade
- Task B9: minor (deferred): pairing limiter global lockout (documented shortcut)
- Task B9: minor (deferred): pipecat deprecation TTSTextFrame(aggregated_by) warning in test output → fold into B10
- Task B10: minor (deferred): README should say openai_api_key required before start; basicConfig INFO noisy libs; docker build unverified (no docker) — verify on HA in Task F
- Task A5: minor (deferred): destructive migration wipes legacy Trigger/Action/CallRecord tables (legacy, removed in A6 — acceptable); avatars 512px no sampling (ok ≤20); no EXIF on API 26-27; urgentRingtoneUri no UI; camera skipped
- Task A5: minor (deferred): temp-image promote on Main (small); orphan .tmp.jpg after process kill
- Task A2: minor (deferred): second fallback call leaves first unresolved (one-call shortcut); stale incoming screen on second ACTION_INCOMING_CALL (onNewIntent) → A4
- Task A2: minor (deferred): declineAction public mutable (test seam); no test for endActiveCall single-notify with connection; rejectActiveCall/answerActiveCall legacy connection-only helpers remain (A6 cleanup)
- Task A3: minor (deferred): unbounded downlink channel (latency after stall until clear/turn end); clear vs in-flight write ~40 ms tail; fallback BT routing unverified; OkHttp adapter untested; goodbye tail ~100 ms clipped
- Task A4: minor (deferred): end-reason race Telecom Disconnected vs engine ended (first wins); persona load failure swallowed; Compose/onNewIntent untested
- Task A6: minor (deferred): persistent mic-denied card w/ shouldShowRequestPermissionRationale + settings link; history refresh vs loadMore race + dedupe by id; statusLabel raw fallback; HyperOS card on all devices; no personas DAO test
- Final: parked — M1 access-log filter sets record.args=None → uvicorn AccessFormatter TypeError on HTTP GET with token= (log line lost, no leak) — Ruling: real, deferred; logging-only — cost if wrong: noisy traceback in add-on log.
- Final: parked — C2 prompt_states may include non-readable allowed-service-domain entities / forbidden domains if configured — Ruling: real, deferred; operator-configured perimeter — cost if wrong: extra entity states sent to OpenAI.
- Final: parked — C1 fillers ("sì per favore", "grazie mille", "…", "-") now AMBIGUOUS — Ruling: fail-closed by design — cost if wrong: AI re-asks "Confermi?".
- Final: parked — HA friendly names unescaped in system prompt (prompt injection via entity names) — Ruling: deferred to phase 2 hardening — cost if wrong: a maliciously named entity could steer the model; gate still requires spoken sì.

## Fase 2 — decisioni

- Ruling: gate for gemini_live/cascaded uses one-shot transcription of the first post-request VAD turn audio (not provider transcripts) — Gemini transcripts have no ids and are sentence-split with timeout flush, so attribution can't be guaranteed — cost if wrong: ~1 s extra latency on confirmations, needs google/openai key for transcriber (free tier on Gemini).
- Ruling: Dario chose Gemini Live free as default (2026-11-25) and asked to keep any system possible.
- Ruling: fold V1 minors into V2 — normalize "" ⇒ None for all optional VoiceProfile str fields in validator (+test); README example default_voice_profile consistent with gemini — cost if wrong: none.
- Ruling: fold V2 minors into V3 dispatch — ScriptedTranscriber returns "" for b"" (+assert bytes), recorder checks 16k mono, Gemini transcriber thinking_budget=0, feeder task done-callback log, add_workers inside try — cost if wrong: none.
- Ruling: openai_compatible with llm_base_url uses llm_api_key or "none", never openai_api_key — avoids leaking OpenAI key to third-party endpoints — cost if wrong: user must set llm_api_key explicitly when pointing base_url at api.openai.com.
- Ruling: replace pipecat piper extra (piper-tts GPL-3.0, ~34 MB, forced by module import) with in-house PiperHttpTTS — we only call an HTTP server — cost if wrong: ~60 lines of own code to maintain.
- V3 fix1 DONE d5fa81b (232). Ruling: cascaded text-LLM non-fatal error also keeps call (turn lost, user can repeat) — cost if wrong: brief silence instead of hangup. Re-review ab2113242c79638a2.
- Ruling: first-attempt ready timeout 8 s when a fallback is usable (15 s otherwise) — avoids ~30 s silence — cost if wrong: slow-but-working primary provider switched to fallback.
- Ruling: any executed HA action in an attempt disables fallback for that call — prevents double execution of non-idempotent services — cost if wrong: rare call ends ai_unavailable instead of falling back.
- Final: parked — confirm_model shared by Gemini/OpenAI transcribers; mismatch fails closed with clear log — Ruling: documented, split later — cost if wrong: all confirmations rejected until config fixed.
- Final: parked — PIPECAT_LIVE_DEFAULT/confirm default constants duplicated, stale on pipecat upgrade — Ruling: deferred — cost if wrong: misleading diagnostic after upgrade.

## Fase 2 — minori rimandati

- Task V2: minor (deferred): pre-roll 0.5 s could include sub-threshold speech (strict parser mitigates); no live Gemini e2e (Task F2)
- Task V3: minor (deferred): Gemini/Anthropic adapters with end_call empty properties unverified live (F2)
- Task V3: minor (deferred): WAVE_FORMAT_EXTENSIBLE rejected; rate 0 not rejected
- Task V4: minor (deferred): fallback LLM may connect briefly before an unread hangup cancels it (wasted quota)
- Task V4: minor (deferred): on_action_start not exception-guarded; loose log assertion
- Task V5: minor (deferred): dangling colon when error null in warning; persona editor guard UI-only
- Final: parked — confirm_model shared by Gemini/OpenAI transcribers; mismatch fails closed with clear log — Ruling: documented, split later — cost if wrong: all confirmations rejected until config fixed.
- Final: parked — PIPECAT_LIVE_DEFAULT/confirm default constants duplicated, stale on pipecat upgrade — Ruling: deferred — cost if wrong: misleading diagnostic after upgrade.

## Fase 4 — follow-up minori (2026-11-26)
- rulegen: indicare nel prompt l'allowlist dei trigger (oggi l'LLM la scopre solo dall'errore al retry).
- automations.create_automation: se il DELETE di pulizia fallisce, create_rule rimette comunque la bozza (possibile duplicato invisibile); POST fuori dal try (timeout dopo scrittura ⇒ niente pulizia).
- info non deduplicate (regola info che oscilla ⇒ notifiche ripetute).

## Fase 5 — decisioni e follow-up (2026-11-26)
- Ruling: away_left_on resolves when someone is home (items not tracked) — cost: an item left on after return isn't reported.
- Ruling: Sentinel proposes no allowed_actions — cost: no "Gestisci tu" for Sentinel alerts.
- Ruling: triage fails open (no LLM/budget/error ⇒ pass at detector level) — cost: possibly extra notifications.
- Ruling: resolved_when can't express "available again"/"anyone home"/battery recovered — S2 adds Escalation.resolve_key(dedupe_key) and the engine closes a sentinel request when its detector no longer produces that key on 2 consecutive evaluations (resolved_when kept as a fast path) — cost if wrong: closes up to ~2 min late.
- Ruling: S2 clips titles to 120 and contexts to 2000 before submit.
- Ruling: "away" = person state != "home" (named zones like Lavoro count as away), deviating from plan's "not_home" — reasonable-person reading of "nobody home" — cost if wrong: away alerts while a person is in a zone flagged as home-like.
- Ruling: info candidates skip triage (can never call; saves budget).
- Ruling: unknown/unavailable person states count as not away (HA restart must not look like everyone left) — cost: away alerts delayed while presence is unknown.
- engine: _run prende _triage_lock anche senza candidati in attesa (attesa inutile dietro triage lente).
- engine: chiave con entità cancellata da HA non si chiude mai (manca commento shortcut).
- unità di misura potenza ignorata (kW/mW); modalità hvac non tradotta nel contesto.

## Climatizzatori e termosifoni (2026-12-22)
- Ruling: il Sentinel propone `climate.turn_off` per ogni `climate` segnalato, senza `auto_ok` — sostituisce "Sentinel proposes no allowed_actions" della Fase 5. "Gestisci tu" continua a non eseguire nulla senza chiamata.
- Ruling: con `input_select.stato_clima` su "Freddo" i termosifoni non sono in uso e il Sentinel non li segnala; se l'entità manca o ha un altro valore contano come prima.

## Promemoria a voce (2026-12-25)
- Ruling: `set_reminder` non passa da `allowed_services` né dalla conferma: può solo far suonare un Echo.
- Ruling: un evento usa `not_from: [unavailable, unknown]`: niente falsi avvisi al riavvio di HA; costo: evento perso se l'entità passa da non disponibile proprio in quel momento.
- Le automazioni a uso singolo si spengono da sole e l'add-on le elimina (`reminders.Cleaner`), anche se alla data scelta la condizione non era vera. Restano solo quelle spente a mano prima di scattare, quelle rinominate e quelle a data singola saltate perché HA era spento.
- Ruling: gli altoparlanti passano da `script.notifica` (convenzione di casa), quindi arriva anche la notifica sul telefono: se l'annuncio fallisce l'avviso non va perso.
- Ruling: la sveglia (`alarm`) solo sugli Echo TECHO5: HA non può creare sveglie native di Google Home, e un annuncio letto una volta non sveglia. `alarm_set` non segnala un rifiuto, quindi si rilegge `alarms_list`.
- Accettato: un promemoria già scattato ma fallito (Echo spento), se poi viene disattivato a mano, viene eliminato.

## Più cose da chiedere a voce (2026-12-26)
- Ruling: le entità per l'AI arrivano da Assist più l'etichetta "Chiamata: visibile", non da nuove esposizioni ad Assist: chiunque parli a un Echo potrebbe comandare serratura e allarme. Costo: un'etichetta da assegnare a mano alle entità nuove.
- Ruling: `automation` è sempre critico: spegnerne una può togliere una protezione.
- Ruling: `schedule_action` rifiuta le azioni critiche, quindi anche le tapparelle (`cover` è in `critical_domains`): quando scatta nessuno può confermare.
- Ruling: la telefonata promemoria è `urgente`: l'ha chiesta Dario, quindi ignora le ore di silenzio.
- Ruling: telecamere solo con etichetta o esposizione; oggi solo `camera.pianerottolo` (generica, RTSP in diretta). La Eufy `camera.esterno_pianerottolo` il 2026-12-26 non avviava lo stream P2P (errore 500) e non dava immagini.
- `input_text` e `text` mai leggibili, neanche nello storico.
- Non fatto: etichettare i `media_player` (molti doppioni tra cast, Music Assistant e TV).
- Un'azione programmata che fallisce non riprova (`continue_on_error`). Una a data singola saltata perché HA era spento resta attiva ma non scatta più: va eliminata a voce o dall'app.
- Da fare: una richiesta di chiamata (anche una telefonata promemoria) che arriva nei pochi secondi del saluto finale viene unita alla chiamata che si chiude e si perde (`add_to_call` mentre `state.ending`).
