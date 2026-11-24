# HA Voice Call — Design (riscrittura)

Data: 2026-11-24 · Stato: bozza da approvare

## 1. Intento

Dario vuole che Home Assistant lo **chiami sul cellulare come una vera telefonata** quando serve una sua decisione, e che risponda un'AI con cui parlare in tempo reale: l'AI spiega la situazione, ascolta, e se lui lo chiede agisce su HA.

Perché: le notifiche push si ignorano; una chiamata, se rara e motivata, no. Il valore del sistema dipende dal fatto che **quando squilla è importante**.

Il progetto attuale (generato da Gemini) ha lo scheletro giusto ma la voce non esiste: il backend rimanda silenzio (`backend/src/main.py:506`), l'app non istanzia mai `AudioRecorder` / `WebSocketCallClient`, `OpenAIProvider` è solo testo, l'autenticazione è scritta per far passare i test (`main.py:432`). Questa è una riscrittura che riusa le parti buone.

## 2. Obiettivi, non-obiettivi, anti-obiettivi

**Obiettivi**
1. Chiamata vocale full-duplex reale: squillo nativo (anche a schermo bloccato), risposta, conversazione con interruzioni (barge-in), l'AI parla per prima.
2. **Provider e voce intercambiabili da configurazione**, senza aggiornare l'app: OpenAI Realtime, Gemini Live, pipeline a pezzi (STT + LLM + TTS, es. Deepgram + Claude/GPT + ElevenLabs).
3. Escalation: **prima notifica; chiamata solo se urgente o se la notifica resta senza risposta**.
4. Regole create da Dario ("chiamami quando…").
5. Rilevamento autonomo di situazioni HA che meritano il suo intervento.
6. L'AI può leggere stati e chiamare servizi HA durante la chiamata, con conferma vocale obbligatoria per le azioni critiche.

**Non-obiettivi (per ora)**
- iOS, più utenti/più telefoni con ruoli diversi.
- Chiamare l'AI di propria iniziativa dal telefono (outgoing). Il design non lo impedisce.
- Interfaccia web di amministrazione oltre a quanto serve all'add-on.

**Anti-obiettivi** (fallimento anche se "funziona")
- Chiamate frequenti o banali: Dario smette di rispondere.
- L'AI esegue un'azione critica senza conferma esplicita, o agisce su entità fuori dal perimetro consentito.
- Chiavi API dentro l'APK o esposte su internet.
- Test che passano grazie a codice scritto per i test (stringhe magiche, prefissi di call_id ammessi, ecc.).

## 3. Vincoli

- **Accesso remoto**: HA è raggiungibile via cloudflared su `https://www.casadario.ovh`. Un hostname pubblico del tunnel trasporta solo HTTP/WebSocket; UDP/WebRTC non confermato.
- **Deployment**: backend come **add-on Home Assistant** (Supervisor), come già impostato (`backend/config.yaml`, `Dockerfile`, `run.sh`). Serve un **hostname cloudflared dedicato** (proposta: `call.casadario.ovh` → porta 8000 dell'add-on). L'ingress HA non è adatto all'app perché richiede la sessione di login HA.
- **Telefono**: Xiaomi 15T Pro, HyperOS / Android 14; servono autostart, nessuna restrizione batteria, schermata di blocco (già documentato nell'handover §6).
- **Firebase**: l'app usa FCM ma nel repo non c'è `google-services.json` né il plugin `com.google.gms.google-services`. Dario deve creare un progetto Firebase; il backend serve il service account JSON.
- Android: `minSdk 26`, `targetSdk 34`, Kotlin + Compose (esistenti).

## 4. Approcci considerati

| | Approccio | Pro | Contro |
|---|---|---|---|
| A | Telefono ↔ provider diretto (token effimero dal backend) | latenza minima | ogni provider va implementato nell'app; cambiare provider = nuovo APK; pipeline a pezzi scomode |
| **B** | **Telefono ↔ backend ↔ provider, backend su Pipecat** | provider/voce cambiano da config; tool HA, sicurezza e log in un punto; Pipecat ha già OpenAI Realtime, Gemini Live, molti STT/LLM/TTS | un salto in più (~50–150 ms); backend esposto via tunnel |
| C | Pipeline Assist di HA | zero backend | a turni, niente barge-in, latenza alta: non sembra una telefonata |

**Scelto: B con Pipecat** (decisione di Dario). Motivo: è l'unico che soddisfa "cambio provider e voce quando voglio".

**Trasporto audio** (decisione di Dario): **WebSocket attraverso cloudflared**. Cancellazione d'eco lato Android (sorgente `VOICE_COMMUNICATION`). Rischio noto: su rete mobile scadente TCP accumula ritardo.
**Fase successiva** (richiesta di Dario): provare WebRTC (Pipecat SmallWebRTC + Cloudflare Realtime TURN, o UDP via tunnel se risulta possibile). **Adottarlo solo se misurato migliore** (vedi §9).

## 5. Architettura

```
 HA Core ──WS (subscribe_events, call_service, config API)──┐
                                                            │
                         ┌──────────── Add-on "HA Voice Call" (FastAPI + Pipecat) ────────────┐
 automazione HA ─event──▶│ EventIntake ─▶ Escalation ─▶ FCM ──────────────────────────────────┼──▶ App Android
 (ha_voice_call_request) │      ▲            │ timer                                            │      │
                         │ Sentinel ─────────┘                                                  │      │ risponde
                         │ (rilevamento autonomo)                                               │      ▼
                         │ CallBot (Pipecat): WS transport ─ VAD ─ servizio voce ─ HA tools ◀───┼── WS audio PCM
                         │ Store SQLite (/data): dispositivi, eventi, chiamate, trascrizioni,    │
                         │                       feedback, profili voce                         │
                         └──────────────────────────────────────────────────────────────────────┘
```

### 5.1 Backend (riscritto)

Python 3.12, FastAPI, **Pipecat** (ultima stabile, versione fissata), `aiosqlite`, `firebase-admin`. Un solo processo.

Moduli:
- **`ha`** — client WebSocket HA (auth con token Supervisor quando gira come add-on, `homeassistant_api: true`), riconnessione, cache stati, `call_service`, `subscribe_events`, API config automazioni. Riusa ciò che è buono di `ha_client.py`.
- **`events`** — `EventIntake`: punto unico d'ingresso per regole utente, Sentinel, test manuali. Normalizza in un `CallRequest` (titolo, contesto, entità coinvolte, azioni consentite, livello, `dedupe_key`).
- **`escalation`** — macchina a stati per evento (§6). Timer persistiti in SQLite (sopravvivono al riavvio).
- **`push`** — FCM data-only `priority=high`; tipi `notify` e `incoming_call`. Token per dispositivo in SQLite.
- **`voice`** — costruzione pipeline Pipecat da un **profilo voce** (§5.3) + tool HA (§7).
- **`sentinel`** — rilevamento autonomo (§8).
- **`rules`** — creazione/gestione regole come automazioni HA (§5.4).
- **`api`** — REST + WS per l'app (§5.5).
- **`store`** — SQLite in `/data/hacall.db`.

Da eliminare: `trigger_engine.py` (sostituito da automazioni HA), `ai_providers/` (sostituito da Pipecat), `call_manager.py`, `audio_handler.py`, l'autenticazione attuale, i test e2e attuali (costruiti attorno ai mock). Da salvare: `parse_confirmation_intent` e pattern di `action_executor.py` (rete di sicurezza), entità reali di `preconfigured_triggers.py` (diventano esempi/regole iniziali), `fcm_sender.py` reale (ripulito).

### 5.2 Protocollo chiamata (app ↔ backend)

- `wss://call.casadario.ovh/ws/call/{call_id}?token=<call_token>`
- `call_token`: casuale, monouso, scade 2 min dopo lo squillo, legato a `call_id`, consegnato nella push FCM. Il WS esistente rimane valido finché la chiamata è attiva.
- Frame **binari** = audio PCM16 mono little-endian. Uplink 16 kHz, downlink 24 kHz (frequenza annunciata nel primo frame di controllo).
- Frame **testo** = JSON di controllo: `ready` (server→app, con formato audio), `transcript` (ruolo, testo, finale sì/no), `action` (proposta/eseguita/fallita), `hangup` (entrambe le direzioni, con motivo), `mute`.
- Serializzatore Pipecat **custom** che implementa questo schema (più semplice su Android del protobuf Pipecat).
- Barge-in: quando Pipecat interrompe il bot, il server manda `{"type":"clear"}` e l'app svuota il buffer di riproduzione.

### 5.3 Profili voce (provider e voce intercambiabili)

Un profilo = nome + tipo + parametri. Esempi:

```yaml
voice_profiles:
  openai_marin:   { type: openai_realtime, model: gpt-realtime, voice: marin }
  gemini_puck:    { type: gemini_live, model: <ultimo live model>, voice: Puck }
  cascata_eleven: { type: cascaded, stt: deepgram, llm: anthropic/<modello>, tts: elevenlabs, tts_voice: <id> }
default_voice_profile: openai_marin
```

- Profili e chiavi API stanno nelle **opzioni dell'add-on**; le chiavi non escono mai dal backend.
- L'app legge l'elenco dei profili (senza chiavi) e può impostare **il profilo predefinito**; ogni regola può forzarne uno.
- Gemini Live non emette eventi di inizio/fine parlato: la pipeline usa VAD Silero + rilevatore di fine turno di Pipecat. Per uniformità VAD locale su tutti i profili.
- Se il profilo scelto fallisce all'avvio (chiave errata, quota), si usa il profilo di riserva `fallback_voice_profile` e lo si registra nella cronologia.

### 5.4 Regole utente

Le regole sono **automazioni HA** con etichetta `ha_voice_call`, la cui azione è:

```yaml
- event: ha_voice_call_request
  event_data:
    title: "Lavatrice finita"
    context: "La lavatrice ha finito e Dario non è in casa."
    level: normale            # info | normale | urgente
    entities: [sensor.lavatrice_power]
    allowed_actions:          # chiamate complete, non semplici permessi
      - service: climate.turn_off
        entity_id: climate.gree_ac_sala_sala
        data: {}
        auto_ok: true         # eseguibile con "Gestisci tu" senza chiamata (solo se non critica)
    resolved_when:            # opzionale: se TUTTE vere, l'escalation si annulla
      - entity_id: person.dario
        state: home
    voice_profile: null       # opzionale
```

- `allowed_actions`: ogni voce è una chiamata completa (servizio + entità + dati). Durante la chiamata l'AI può proporre solo queste, più l'allowlist globale; i parametri variabili (es. `temperature`) sono ammessi solo se la voce dichiara `data_schema` con i campi liberi.
- `resolved_when`: se manca, la regola non si annulla da sola (scelta conservativa: niente annullamenti sbagliati). Il generatore di regole da testo lo compila quando la condizione è chiaramente reversibile.

Il backend ascolta `ha_voice_call_request` via WS: nessun webhook, nessun segreto in HA. Dario può scriverle a mano in HA.

**Dall'app**: Dario descrive la regola a parole ("chiamami se il cancello resta aperto più di 10 minuti di notte"). Il backend usa un LLM testuale con l'elenco delle entità reali per generare l'automazione, l'app mostra un'anteprima leggibile (+ YAML), Dario conferma, il backend la crea con l'API config di HA. L'app elenca, attiva/disattiva ed elimina le automazioni con quell'etichetta.

I trigger di `preconfigured_triggers.py` diventano un pacchetto di regole iniziali proposte (non attivate in automatico).

### 5.5 API per l'app

Autenticazione: **chiave dispositivo**. Pairing: l'add-on ha l'opzione `pairing_code` (generata al primo avvio, visibile nel log/opzioni); l'app la invia una volta a `POST /api/pair` e riceve una chiave dispositivo casuale (salvata cifrata sull'app, hash in SQLite). Tutte le API richiedono `Authorization: Bearer <chiave dispositivo>`; rate limit sul pairing.

Endpoint: pairing, registrazione token FCM, risposta alle notifiche (`call_me`/`ignore`/`handle_it`/`mute_similar`), profili voce (lettura + default), regole (elenco/crea da testo/anteprima/attiva/elimina), cronologia (chiamate, trascrizioni, azioni), test chiamata.

### 5.6 App Android (riusata e ricollegata)

- Tenere: `HAFirebaseMessagingService`, `HACallConnectionService`/`HACallConnection` (Telecom self-managed), `CallNotificationManager`, schermate Compose, Room per cache locale.
- **Nuovo/da collegare**: un `CallAudioEngine` avviato da `HACallConnection.onAnswer()` in un foreground service `phoneCall|microphone`: `AudioRecord` (`VOICE_COMMUNICATION`, 16 kHz, `AcousticEchoCanceler`/`NoiseSuppressor` se disponibili), `AudioTrack` (`USAGE_VOICE_COMMUNICATION`, 24 kHz), `WebSocketCallClient` (OkHttp) con il protocollo §5.2. Mute, vivavoce e fine chiamata passano da Telecom.
- Notifiche di tipo `notify` con azioni "Chiamami / Ignora / Gestisci tu / Non segnalare più" che chiamano l'API.
- Chiamata non risposta in 45 s → l'app chiama `POST /api/calls/{id}/decline` con `{"reason":"no_answer"}` (stesso endpoint con `"rejected"` se Dario rifiuta). Nessun WebSocket viene aperto per una chiamata non risposta: il call token resta riservato alla chiamata accettata.
- Impostazioni: URL backend, pairing, profilo voce predefinito, ore di silenzio (inviate al backend).
- Rimuovere la cronologia salvata solo in locale come fonte di verità: la fonte è il backend.

### 5.7 Personalizzazione (richiesta di Dario)

- **Identità del chiamante ("persona")**: nome visualizzato, immagine (scelta dalla galleria o fotocamera, ritagliata tonda), suoneria, vibrazione. Modificabili in qualsiasi momento dall'app.
- Più persone salvabili (es. "Casa", "Allarme"); una predefinita, e ogni regola può indicare `persona: <nome>` in `event_data`. Per livello: suoneria diversa opzionale per `urgente`.
- Le immagini e le suonerie restano **sul telefono**; il backend conosce solo l'id della persona (che arriva nella push e mostra nome/foto nella schermata di squillo, nella notifica e nella chiamata attiva). L'elenco delle persone viene sincronizzato al backend solo come id + nome, per poterle scegliere nelle regole.
- La persona può essere legata a un profilo voce predefinito (es. "Allarme" → voce più seria), sovrascrivibile dalla regola.
- Anche il nome con cui l'AI si presenta e il tono (formale/informale) fanno parte della persona e finiscono nel prompt di sistema.

## 6. Escalation

Livelli per ogni `CallRequest`:

| Livello | Comportamento |
|---|---|
| `info` | solo notifica |
| `normale` | notifica → se nessuna risposta entro `T` (default 5 min) → chiamata |
| `urgente` | chiamata subito (+ notifica) |

- Chiamata non risposta → un nuovo tentativo dopo 2 min → poi notifica persistente "chiamata persa".
- Risposta alla notifica: "Chiamami" = chiamata ora; "Ignora" = chiuso; "Gestisci tu" = il backend esegue direttamente le `allowed_actions` con `auto_ok: true` e non critiche (nessun LLM), poi notifica l'esito; il pulsante compare solo se ne esiste almeno una; "Non segnalare più" = soppressione per `dedupe_key` (regole: disattiva quell'automazione dopo conferma; Sentinel: aggiunge alla lista soppressioni).
- **Ore di silenzio** (default 23:00–07:30, configurabili): `normale` non diventa chiamata finché non finiscono; `urgente` chiama sempre.
- Deduplicazione: stesso `dedupe_key` con escalation aperta → non riparte, aggiorna il contesto.
- Se la condizione rientra prima della chiamata (es. la finestra viene chiusa), l'escalation si annulla: regole utente tramite `resolved_when`, Sentinel tramite la logica del rilevatore stesso.
- **Una sola chiamata alla volta.** Richieste concorrenti:
  - chiamata in corso → la nuova richiesta viene **aggiunta alla chiamata attiva** (il bot riceve il contesto e la cita al primo momento utile) e marcata come gestita in quella chiamata;
  - chiamata che sta squillando → la nuova richiesta si accoda alla stessa chiamata;
  - più escalation `normale` in attesa → quando la prima scade, **una sola chiamata** le raccoglie tutte;
  - `urgente` → chiama subito e assorbe le `normale` in attesa;
  - tetto anti-spam: al massimo 1 chiamata non urgente ogni 30 min; quelle in eccesso si accorpano alla successiva.

## 7. Durante la chiamata: contesto e tool HA

- All'avvio il bot riceve: motivo della chiamata, stato attuale delle entità coinvolte, azioni consentite, ora, chi è a casa. L'AI parla per prima, in italiano, in modo breve.
- Tool:
  - `get_state(entity_id)` — solo entità del perimetro (entità della richiesta + aree/domìni dichiarati nelle opzioni come leggibili).
  - `call_service(domain, service, entity_id, data)` — solo servizi in `allowed_actions` della richiesta, più un allowlist globale configurabile; domìni sempre vietati: `shell_command`, `command_line`, `hassio`, `python_script`, `script` non in allowlist.
  - `end_call()`.
- **Azioni critiche** (`lock`, `alarm_control_panel`, `cover` di garage/cancello, `valve`, e quanto marcato critico): il tool risponde `needs_confirmation`; l'esecuzione avviene solo se l'ultima frase trascritta di Dario passa `parse_confirmation_intent == AFFIRMATIVE`. Doppio controllo: modello + regex.
  - Tempistica: con i modelli speech-to-speech la trascrizione dell'utente può arrivare **dopo** la tool call. La seconda chiamata (`confirm=true`) attende fino a 3 s la trascrizione finale del turno utente **successivo** alla richiesta di conferma (identificato da un contatore di turni, non da "l'ultima frase"). Se non arriva o non è `AFFIRMATIVE`, il tool rifiuta e chiede al modello di richiedere conferma. In dubbio si fallisce chiusi.
  - La trascrizione utente usata per questo controllo viene dalla trascrizione d'ingresso del provider se disponibile, altrimenti da uno STT di Pipecat sulla stessa traccia audio.
- Fine chiamata: trascrizione, azioni ed esito salvati in SQLite; evento HA `ha_voice_call_ended` con il riassunto (utilizzabile da altre automazioni).

## 8. Sentinel (rilevamento autonomo)

Due livelli, per restare economico e prevedibile:

1. **Rilevatori deterministici** sugli eventi `state_changed`, configurabili e disattivabili. Set iniziale:
   - finestra/porta aperta da > N min con clima/riscaldamento acceso nella stessa area;
   - nessuno in casa e: clima acceso, prese ad alto consumo accese, luci accese, cancello/garage aperto;
   - perdita d'acqua, fumo, gas, sirena allarme → `urgente`;
   - porta/cancello aperto di notte oltre N min;
   - dispositivo critico `unavailable` da > N min (allarme, valvole, sensori allagamento);
   - batterie sotto il 10% di sensori critici → `info`.
   L'associazione tra entità e area usa il registro aree/dispositivi di HA.
2. **Triage LLM** (modello testuale economico, configurabile) su ogni candidato: conferma o scarta, assegna il livello (mai oltre quello del rilevatore, tranne i casi di sicurezza), scrive il contesto della chiamata. Limite di spesa: massimo N chiamate LLM all'ora.

Ogni rilevamento passa da Escalation. Il feedback "Ignora / Non segnalare più" viene salvato e il triage lo riceve come esempi negativi. Target: **≤ 2 chiamate non richieste a settimana**; la cronologia mostra perché il sistema ha chiamato.

## 9. Fasi di consegna

1. **Chiamata reale end-to-end**: backend nuovo minimo (pairing, FCM, Pipecat con profilo OpenAI Realtime, tool `get_state`/`call_service` con conferme, cronologia), app ricollegata, endpoint "chiamata di prova". Criterio: Dario riceve la chiamata a schermo bloccato su 4G, l'AI parla entro 2 s dalla risposta, barge-in funziona, nessuna eco udibile.
2. **Profili voce**: Gemini Live + almeno una pipeline a pezzi; cambio dall'app.
3. **Regole + escalation**: evento `ha_voice_call_request`, macchina a stati, notifiche con azioni, ore di silenzio.
4. **Regole dall'app**: creazione da testo con anteprima.
5. **Sentinel**.
6. **Prova WebRTC/UDP**: misura su 4G della latenza di turno (fine parlato Dario → primo audio AI) e dei buchi audio, WS vs WebRTC. Si adotta WebRTC solo se p50 migliora di ≥ 150 ms o se i buchi calano in modo evidente; altrimenti si resta su WS.

## 10. Test

- Unit test reali dei moduli (escalation, store, parse conferma, perimetro tool, serializzatore).
- Test d'integrazione del bot con un servizio voce finto **solo nei test**, mai codice di produzione che riconosce i test.
- Un'istanza HA di prova (container `homeassistant/home-assistant`) per testare client HA e creazione automazioni.
- Prova manuale su telefono per ogni fase (criteri in §9).

## 11. Lasciato al builder

- Struttura interna dei moduli e nomi dei file.
- Libreria SQLite/migrazioni, formato log.
- Dettaglio dei valori di default (N minuti dei rilevatori) entro le indicazioni sopra.
- UI Compose: riuso e adattamento delle schermate esistenti.
- Scelta dello specifico rilevatore di fine turno Pipecat.
