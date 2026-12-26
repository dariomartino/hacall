# HA Voice Call

Add-on per Home Assistant che ti **chiama sul telefono** (chiamata vera, con squillo) e ti fa parlare con un assistente AI vocale in tempo reale (OpenAI Realtime). L'assistente può leggere e controllare la casa tramite Home Assistant. Il backend è FastAPI + Pipecat; l'app Android (cartella `android/`) riceve la push, squilla e porta l'audio.

## Installazione dell'add-on (locale)

1. Copia la cartella `backend/` in `/addons/ha_voice_call` sul tuo Home Assistant (via Samba: share `addons`, oppure via SSH). Il contenuto di `backend/` deve stare direttamente dentro `ha_voice_call` (lì ci sono `config.yaml` e `Dockerfile`). Non copiare `.venv`.
2. In Home Assistant: Impostazioni → Add-on → Add-on Store → ⋮ (in alto a destra) → **Controlla aggiornamenti**.
3. In fondo alla pagina compare "Add-on locali" → **HA Voice Call** → Installa. Il primo build scarica le dipendenze e richiede qualche minuto.
   **Prima installazione: leggi il log del build** (Impostazioni → Sistema → Log → Supervisor, oppure il messaggio di errore dell'installazione). Se il build fallisce, il motivo è lì e non nel log dell'add-on.
4. Compila le opzioni (sotto), poi Avvia. `openai_api_key` va inserita prima dell'avvio: se è vuota Home Assistant rifiuta di avviare l'add-on.

## Opzioni

| Opzione | Significato |
|---|---|
| `public_url` | Facoltativa e non usata: l'app usa l'URL del backend impostato nell'app stessa. Puoi lasciarla vuota |
| `google_api_key` | Chiave API Google AI Studio, per i profili `gemini_live` (segreto) |
| `openai_api_key` | Chiave API OpenAI (segreto, facoltativa) |
| `anthropic_api_key`, `deepgram_api_key`, `elevenlabs_api_key` | Chiavi dei componenti dei profili `cascaded` (segreti, facoltative) |
| `rules_model` | Facoltativo: modello che scrive le regole create dall'app (default `gemini-flash-latest` con `google_api_key`, altrimenti `gpt-5-mini`) |
| `confirm_model` | Facoltativo: modello che trascrive la conferma vocale per `gemini_live` e `cascaded` (default `gemini-2.5-flash` con `google_api_key`, altrimenti `gpt-4o-mini-transcribe`) |
| `voice_profiles` | Lista di profili voce, vedi "Scegliere la voce" |
| `fallback_voice_profile` | Facoltativo: profilo di riserva, deve esistere in `voice_profiles` |
| `default_voice_profile` | Nome del profilo usato di default (deve esistere in `voice_profiles`) |
| `critical_domains` | Domini o `entity_id` che chiedono conferma vocale prima dell'azione (default: `lock`, `alarm_control_panel`, `valve`, `cover`). Serratura, allarme, pulsanti, automazioni, cancello e garage la chiedono sempre, anche se non sono in elenco |
| `readable_domains` | Domini aggiuntivi leggibili dall'AI |
| `allowed_services` | Servizi HA che l'AI può chiamare, formato `dominio.servizio` |
| `pairing_code` | Codice di associazione app; se vuoto ne viene generato uno di 8 cifre e salvato |
| `sentinel_*` | Opzioni del Sentinel, vedi "Sentinel: quando la casa ti chiama da sola" |
| `firebase_credentials_path` | Default `/config/firebase.json`, di norma non va toccato |

Esempio:

```yaml
google_api_key: "<chiave AI Studio>"
voice_profiles:
  - name: "gemini"
    type: "gemini_live"
    voice: "Puck"
default_voice_profile: "gemini"
allowed_services:
  - light.turn_on
  - light.turn_off
  - climate.turn_off
  - climate.set_temperature
readable_domains:
  - sensor
  - binary_sensor
```

## Scegliere la voce

Ogni profilo in `voice_profiles` ha un `type`: `gemini_live`, `openai_realtime` oppure `cascaded` (STT + LLM + TTS separati, cloud o locali). Il profilo predefinito è `gemini`.

Un profilo a cui mancano chiavi o campi non blocca l'add-on: viene segnalato nel log e risulta non disponibile in `GET /api/voice-profiles` (`available: false`, `error`).

### Gemini (gratuito, predefinito)

Ottieni la `google_api_key` da Google AI Studio: aistudio.google.com, poi "Get API key". Il piano gratuito ha limiti d'uso. Attenzione: sul piano gratuito Google può usare i dati (audio e testo) per migliorare i propri prodotti.

```yaml
google_api_key: "<chiave AI Studio>"
voice_profiles:
  - name: "gemini"
    type: "gemini_live"
    voice: "Puck"
default_voice_profile: "gemini"
```

### OpenAI Realtime

```yaml
openai_api_key: "<la tua chiave OpenAI>"
voice_profiles:
  - name: "marin"
    type: "openai_realtime"
    model: "gpt-realtime"
    voice: "marin"
default_voice_profile: "marin"
```

### Cascaded: componenti supportati

| Campo | Valori | Chiave usata |
|---|---|---|
| `stt` | `deepgram`, `openai` | `deepgram_api_key`, `openai_api_key` |
| `llm` | `openai_compatible`, `anthropic`, `google` | vedi sotto, `anthropic_api_key`, `google_api_key` |
| `tts` | `elevenlabs`, `openai`, `google`, `piper` | `elevenlabs_api_key`, `openai_api_key`, `google_api_key`, nessuna (`tts_base_url`) |

- `stt: google` non è supportato: lo STT Google di Pipecat richiede un service account Google Cloud, non funziona con la chiave AI Studio.
- `tts: google` usa Gemini TTS con la `google_api_key` di AI Studio.
- `tts: elevenlabs` richiede `tts_voice` (l'ID della voce ElevenLabs) e `tts: piper` richiede `tts_voice` (il nome del modello, ad esempio `it_IT-paola-medium`). Per `openai` e `google` `tts_voice` è facoltativo: se vuoto si usa la voce predefinita del servizio.
- `tts_base_url` di Piper è l'indirizzo del server HTTP di Piper (`python -m piper.http_server`), ad esempio `http://<host>:5000`: il testo viene inviato a `<tts_base_url>/synthesize`.
- `llm: openai_compatible` senza `llm_base_url` usa OpenAI con `openai_api_key`. Con `llm_base_url` usa `llm_api_key` (o nessuna chiave, ad esempio per Ollama): la `openai_api_key` non viene mai inviata a un endpoint diverso da OpenAI.
- Con `llm_base_url` impostato, prima di rispondere alla chiamata il backend verifica che l'endpoint risponda (`GET <llm_base_url>/models`, 5 s). Se non risponde la chiamata termina subito con "AI non disponibile".
- `stt_model`, `llm_model`: facoltativi, se vuoti si usa il modello predefinito del servizio.

### Cascaded locale (Ollama + Piper)

STT con OpenAI, LLM locale via Ollama, voce locale via Piper (server HTTP). `llm_api_key` non serve per Ollama.

```yaml
openai_api_key: "<chiave per la trascrizione>"
voice_profiles:
  - name: "locale"
    type: "cascaded"
    stt: "openai"
    llm: "openai_compatible"
    llm_base_url: "http://ollama:11434/v1"
    llm_model: "llama3.1"
    tts: "piper"
    tts_base_url: "http://piper:5000"
    tts_voice: "it_IT-paola-medium"
    language: "it"
```

### Cascaded con OpenRouter

```yaml
deepgram_api_key: "<chiave Deepgram>"
elevenlabs_api_key: "<chiave ElevenLabs>"
voice_profiles:
  - name: "openrouter"
    type: "cascaded"
    stt: "deepgram"
    llm: "openai_compatible"
    llm_base_url: "https://openrouter.ai/api/v1"
    llm_api_key: "<chiave OpenRouter>"
    llm_model: "anthropic/claude-sonnet-4.5"
    tts: "elevenlabs"
    tts_voice: "<ID voce ElevenLabs>"
```

Per i profili `gemini_live` e `cascaded` la conferma vocale usa una trascrizione separata: serve `google_api_key` oppure `openai_api_key`. Il modello si cambia con `confirm_model`.

Modelli Gemini Live: all'avvio, con `google_api_key` impostata, il log elenca i modelli Live che la tua chiave può usare (riga `Gemini Live models available to this key: ...`) e segnala con un WARNING se il `model:` del profilo (o quello predefinito, se vuoto) o il `confirm_model` non è disponibile. Leggi quella riga e imposta `model:` di conseguenza.

## Firebase (notifiche push)

Serve il file JSON del service account Firebase (Console Firebase → Impostazioni progetto → Account di servizio → Genera nuova chiave privata).

- Percorso sull'host per un add-on locale: `/addon_configs/2db85c17_ha_voice_call/firebase.json` (raggiungibile via Samba, share `addon_configs`)
- Percorso nel container: `/config/firebase.json` (è il default di `firebase_credentials_path`)

Il file deve chiamarsi esattamente `firebase.json`. Riavvia l'add-on dopo averlo copiato. Se manca, il backend parte lo stesso ma le chiamate di prova rispondono 503 `push_unavailable` (vedi l'errore nel log).

## Hostname cloudflared

Nel tunnel cloudflared aggiungi l'hostname pubblico:

- `call.casadario.ovh` → `http://local-ha-voice-call:8000`

Se l'hostname interno non risolve (cloudflared non gira come add-on o su un'altra rete), usa l'IP di casa:

- `call.casadario.ovh` → `http://<IP HA>:8000`

Nell'app imposta poi `https://call.casadario.ovh` come URL del backend.

## App Android

### Firebase per l'app

1. Nella Console Firebase, nello stesso progetto del service account, aggiungi un'app **Android** con nome pacchetto `com.dario.hacall`.
2. Scarica `google-services.json` e mettilo in `android/app/google-services.json`. Senza questo file l'app si compila lo stesso ma senza notifiche push (il build stampa un warning).
   **Nota:** ora il file è nella radice del repository (`google-services.json`): spostalo in `android/app/`. Il file è già escluso da git.

### Build e installazione

Serve il JDK 17 (`JAVA_HOME` deve puntarci) e l'Android SDK.

```
cd android
gradlew.bat assembleDebug
```

L'APK è in `android/app/build/outputs/apk/debug/app-debug.apk`. Installalo con `adb install -r android/app/build/outputs/apk/debug/app-debug.apk` (debug USB attivo), oppure copialo sul telefono e aprilo (consenti l'installazione da origini sconosciute).

### Impostazioni Xiaomi / HyperOS

Senza queste impostazioni il telefono non squilla quando l'app è chiusa o lo schermo è bloccato. In Impostazioni → App → Gestisci app → HA Voice Call:

- **Avvio automatico**: attivo.
- **Risparmio batteria**: Nessuna restrizione.
- **Altre autorizzazioni** → **Mostra sulla schermata di blocco**: consentito.
- **Notifiche**: consentite, comprese le **notifiche a schermo intero** (l'app mostra una scheda in Home se mancano).
- **Microfono**: consentito (se lo neghi, la Home mostra "Microfono non consentito" con il pulsante per le impostazioni).

### Associazione

1. Avvia l'add-on e leggi il codice di associazione nel log (sotto).
2. Nell'app: Impostazioni → **URL del backend** (es. `https://call.casadario.ovh`) e **Codice di associazione** → **Associa**.
3. Compare "Dispositivo associato". Torna alla Home: lo stato mostra "Home Assistant connesso".

## Associazione dell'app

All'avvio l'add-on scrive nel log una riga:

```
Codice di associazione app: XXXXXXXX
```

Leggila da Add-on → HA Voice Call → Log. Se non l'hai impostato tu in `pairing_code`, il codice generato resta salvato in `/data/pairing_code` e non cambia ai riavvii. Nell'app inserisci l'URL del backend e questo codice. Dopo 5 tentativi errati ravvicinati l'app riceve 429 `too_many_attempts`.

## Prova

1. Controlla `https://call.casadario.ovh/health`: deve rispondere `{"ok":true,"ha_connected":true}`. Se `ha_connected` è `false`, il backend non raggiunge Home Assistant: guarda il log.
2. Associa l'app, poi dall'app avvia la **chiamata di prova** (internamente `POST /api/calls/test`). Il telefono squilla; rispondi e parla.
3. Esito e trascrizione restano nello storico chiamate dell'app (`GET /api/calls`).

## Chiamare casa

Puoi anche essere tu a chiamare casa, senza aspettare una segnalazione:

- nella schermata principale dell'app tocca **Chiama casa**;
- oppure aggiungi alla schermata Home del telefono il widget **Chiama casa** (1x1, ridimensionabile) e toccalo.

Si apre la schermata di chiamata, senti due squilli e poi risponde l'AI ("Ciao Dario, dimmi"), con il tono della persona predefinita. L'app usa `POST /api/calls/outgoing`: non parte nessuna notifica push e non c'è attesa di risposta. Se è già in corso un'altra chiamata ricevi un errore (409); se nessun profilo voce è utilizzabile l'errore è 503. Il widget funziona solo con l'app associata: altrimenti apre l'app. La chiamata compare nello storico come le altre, con titolo "Chiamata di Dario".

## Android Auto

In auto, con il telefono collegato ad Android Auto:

- l'icona **Chiama casa** compare tra le app multimediali di Android Auto. Aprila e tocca la riga **Chiama casa**: la chiamata parte come dal telefono (squilli, poi l'AI), anche con il telefono bloccato in tasca. Durante la chiamata la stessa riga diventa **Riattacca**. Solo il tocco chiama: la ripresa automatica della musica e i tasti play/pausa del volante non fanno partire niente;
- quando casa ti chiama, la chiamata compare sul display dell'auto con Rispondi/Rifiuta;
- audio e microfono passano dall'auto, sia per le chiamate in arrivo sia per quelle che fai tu.

Fuori dall'auto non cambia niente: le chiamate usano il percorso di sempre.

L'app non arriva dal Play Store, quindi Android Auto va preparato una volta:

1. Sul telefono apri Impostazioni → App → Android Auto → **Impostazioni aggiuntive nell'app**.
2. In fondo tocca **Versione e info sulle autorizzazioni** 10 volte, poi conferma **OK**: si attiva la modalità sviluppatore.
3. Dal menu ⋮ in alto a destra apri **Impostazioni sviluppatore** e attiva **Origini sconosciute**.
4. Scollega e ricollega il telefono all'auto. In Android Auto → **Personalizza Avvio app** controlla che **Chiama casa** sia visibile.
5. Concedi il **Microfono** all'app (vedi sopra). Il permesso **Dispositivi nelle vicinanze** (Bluetooth) è facoltativo: serve solo a mostrare il nome dell'auto tra le uscite audio.

Perché un'app "multimediale": "Origini sconosciute" vale per le app multimediali ma **non** per quelle costruite con la Car App Library ([documentazione Google](https://developer.android.com/training/cars/testing)). L'app contiene anche una schermata Car App Library con il pulsante grande, che in auto compare solo se l'app è installata da un canale di **test interno** del Play Console. Le chiamate in arrivo e l'audio in auto non dipendono dall'icona.

## Prova delle azioni (conferma vocale)

Opzioni di esempio:

```yaml
allowed_services:
  - cover.open_cover
  - cover.close_cover
  - light.turn_on
  - light.turn_off
readable_domains:
  - cover
  - light
  - climate
```

`cover` è tra i `critical_domains` di default, quindi aprire una tapparella richiede conferma; le luci no. Le entità di questi domini compaiono nel prompt dell'AI (massimo 60), così l'AI usa gli `entity_id` veri.

1. Avvia la chiamata di prova e chiedi di aprire una tapparella (cover).
2. L'AI chiede conferma ("Confermi?"). Rispondi **"no"**: non succede nulla.
3. Chiedi di nuovo di aprirla. Alla domanda di conferma rispondi **"sì"**: la tapparella si apre.
4. Chiedi di accendere una luce: l'azione non è critica e viene eseguita subito, senza conferma.

L'AI non deve mai suggerirti la parola da dire (per esempio "dimmi sì"): in vivavoce la sua stessa voce potrebbe tornare nel microfono e confermare da sola. Se lo fa, segnalalo. Sono conferme valide solo risposte brevi e nette ("sì", "sì, procedi", "confermo", "va bene, fallo", "ok"); domande, esitazioni ("sì, però dopo") o frasi più lunghe non confermano.

## Regole: farsi chiamare da un'automazione

Un'automazione può chiederti attenzione sparando l'evento `ha_voice_call_request`. L'add-on ti manda una notifica e, secondo il livello, ti chiama.

Esempio: finestra della cucina aperta da più di 10 minuti con il riscaldamento acceso.

```yaml
alias: Finestra cucina aperta con riscaldamento
trigger:
  - platform: state
    entity_id: binary_sensor.finestra_cucina_contact
    to: "on"
    for: "00:10:00"
condition:
  - condition: not
    conditions:
      - condition: state
        entity_id: climate.termostato_cucina   # sostituisci con il tuo climate
        state: "off"
action:
  - event: ha_voice_call_request
    event_data:
      title: "Finestra cucina aperta"
      context: "La finestra della cucina è aperta da più di 10 minuti e il riscaldamento è acceso."
      level: normale
      entities:
        - binary_sensor.finestra_cucina_contact
        - climate.termostato_cucina
      resolved_when:
        - entity_id: binary_sensor.finestra_cucina_contact
          state: "off"
      allowed_actions:
        - service: climate.turn_off
          entity_id: climate.termostato_cucina
          auto_ok: true
```

Campi di `event_data`:

| Campo | Significato |
|---|---|
| `title` | Obbligatorio, max 120 caratteri |
| `context` | Testo per l'AI, max 2000 caratteri (default vuoto) |
| `level` | `info`, `normale` (default) o `urgente` |
| `entities` | Entità rilevanti per la chiamata |
| `allowed_actions` | Lista di `{service, entity_id, data?, auto_ok?}`: azioni consentite in più per questa richiesta. `auto_ok: true` le rende eseguibili dal pulsante "Gestisci tu" |
| `resolved_when` | Lista di `{entity_id, state}`: quando **tutte** valgono la richiesta si risolve da sola (notifica rimossa, chiamata in attesa annullata; una chiamata già in corso non viene toccata) |
| `voice_profile` | Profilo voce per la chiamata (facoltativo) |
| `links` | Fino a 2 pulsanti `{title, uri}` sulla notifica e sulla chiamata in arrivo. `title` max 30 caratteri; `uri` max 500: `app://<pacchetto>` apre quell'app, altrimenti un indirizzo con schema (`https://...`; non `file:` o `content:`). Toccarli non risponde né rifiuta la chiamata. Android mostra al massimo 3 pulsanti: quelli dell'app hanno la precedenza |
| `dedupe_key` | Default: l'entità dell'automazione, altrimenti `title`. Con una richiesta già aperta con la stessa chiave non ne parte un'altra: aggiorna il contesto e i `links` e tiene il livello più alto |

Un payload non valido non genera né notifica né chiamata: nel log dell'add-on c'è un WARNING con il campo sbagliato.

Esempio campanello, con un pulsante che apre l'app Eufy per parlare con chi ha suonato:

```yaml
action:
  - event: ha_voice_call_request
    event_data:
      title: "Suonano alla porta"
      level: urgente
      dedupe_key: campanello
      links:
        - title: "🎙️ Parla"
          uri: "app://com.oceanwing.battery.cam"
```

### Livelli

| Livello | Cosa succede |
|---|---|
| `info` | Solo notifica |
| `normale` | Notifica; se non rispondi entro `normal_call_delay_min` parte la chiamata |
| `urgente` | Chiamata subito, più la notifica; assorbe le richieste `normale` in attesa |

Se la chiamata non viene risposta (non risposta o rifiutata) c'è un nuovo tentativo dopo `retry_delay_min`, poi una notifica persistente "Chiamata persa" con il pulsante "Richiama".

### Ore di silenzio e nuove opzioni

| Opzione | Default | Significato |
|---|---|---|
| `quiet_hours_start`, `quiet_hours_end` | `23:00`, `07:30` | Ora locale, la finestra può passare la mezzanotte. In questo periodo `normale` non chiama: la chiamata slitta alla fine. `urgente` chiama sempre, `info` non cambia |
| `normal_call_delay_min` | 5 | Minuti prima della chiamata per un `normale` senza risposta |
| `retry_delay_min` | 2 | Minuti prima del secondo tentativo |
| `min_call_interval_min` | 30 | Al massimo una chiamata non urgente ogni tanti minuti; le richieste in eccesso aspettano e si uniscono alla chiamata successiva |

Una sola chiamata alla volta: se una chiamata è già attiva la richiesta le viene passata come nota, se sta squillando viene aggiunta al suo contesto; più richieste `normale` scadute finiscono in un'unica chiamata.

### Pulsanti della notifica

| Pulsante | Effetto |
|---|---|
| Chiamami | Chiama subito, anche nelle ore di silenzio (vale anche per le notifiche `info`) |
| Ignora | La richiesta passa a "ignorata" |
| Gestisci tu | Compare solo se ci sono azioni eseguibili. Esegue solo le azioni con `auto_ok: true` il cui dominio non è in `critical_domains` né tra quelli vietati. Nessuna AI coinvolta; poi arriva una notifica con l'esito |
| Non segnalare più | Se l'automazione sorgente è nota la spegne (`automation.turn_off`); altrimenti silenzia la `dedupe_key` |
| Richiama | Sulla notifica "Chiamata persa": richiama subito, anche nelle ore di silenzio |

Se la richiesta è già chiusa (risolta, gestita, ignorata) "Chiamami" e "Gestisci tu" mostrano la notifica "Già chiusa".

Annullare "Non segnalare più":

- con un'automazione nota basta riattivarla in Home Assistant (Impostazioni → Automazioni): le chiamate riprendono subito;
- senza un'automazione nota (evento lanciato da uno script, dagli Strumenti per sviluppatori o da un'automazione non riconosciuta) il silenzio è permanente per quella `dedupe_key`, cioè il campo `dedupe_key` dell'evento o, se manca, il suo `title`. Per ricevere di nuovo la segnalazione cambia `dedupe_key` (o `title`) nell'evento.

### Cosa vede l'AI

Le entità elencate all'AI sono quelle esposte ad Assist (Impostazioni → Assistenti vocali → Esponi), più quelle con l'etichetta "Chiamata: visibile"; se non ne hai esposta nessuna, vale `allowed_services`/`readable_domains`. Le azioni restano comunque limitate ad `allowed_services` (più le `allowed_actions` della singola regola) e i domini critici chiedono sempre conferma vocale.

## Creare una regola dall'app

Dall'app apri **Regole** (elenco) → pulsante **+** (Nuova regola), descrivi in parole cosa vuoi (ad esempio "chiamami se la porta del garage resta aperta più di 10 minuti"; ci sono 6 esempi da toccare) e premi **Genera**. Mentre l'AI lavora l'app mostra "Sto preparando la regola…" (può volerci fino a un paio di minuti). L'anteprima mostra nome, livello, riassunto, le azioni possibili (quelle segnate "eseguibile con Gestisci tu" si possono eseguire dal pulsante "Gestisci tu" della notifica, senza chiamata) e il YAML (**Mostra YAML**). Se va bene premi **Crea regola**, altrimenti scrivi nel campo, che si svuota dopo ogni bozza, solo cosa cambiare e premi **Modifica**.

Nell'elenco **Regole**: l'interruttore attiva o disattiva la regola, il cestino (o una pressione lunga) la elimina, un tocco ne mostra il YAML, **Aggiorna** ricarica l'elenco. L'app non modifica una regola già creata: per cambiarla creane una nuova oppure modificala in Home Assistant.

- L'automazione è scritta da un LLM: Gemini (`gemini-flash-latest`) se `google_api_key` è impostata, altrimenti OpenAI (`gpt-5-mini`) con `openai_api_key`. Senza nessuna delle due la generazione risponde 503 `rules_llm_unavailable`. L'opzione `rules_model` cambia il modello.
- Le azioni dell'automazione sono sempre e solo l'evento `ha_voice_call_request`, costruito dal backend: l'LLM sceglie solo trigger, condizioni e contenuto della richiesta, mai altre azioni.
- Le entità devono esistere in Home Assistant, e Home Assistant valida trigger e condizioni; se qualcosa non torna l'app mostra il motivo.
- Trigger ammessi: `state`, `numeric_state`, `time`, `time_pattern`, `sun`, `zone`, `template`, `event`. Un trigger `event` non può usare `ha_voice_call_request` o `ha_voice_call_ended` (la regola chiamerebbe sé stessa).
- Le regole create hanno l'etichetta `ha_voice_call`. L'elenco dell'app mostra le automazioni con quell'etichetta, comprese quelle scritte a mano.
- Puoi modificarle o eliminarle anche in Home Assistant: Impostazioni → Automazioni, filtro etichetta `ha_voice_call`.

## Promemoria e sveglie a voce

In chiamata puoi chiedere un promemoria su qualunque dispositivo in grado di darlo:

| Dispositivo | Cosa fa |
|---|---|
| Echo con firmware TECHO5 (hanno l'azione `esphome.<nome>_reminder_set`) | Suona, legge il testo e lo lascia sullo schermo finché non lo tocchi. Può fare anche da **sveglia**, che suona finché non la spegni |
| Google Home e Nest, soundbar, TV, tablet con Fully Kiosk | Legge il testo una volta, tramite `script.notifica`, che manda anche una notifica al telefono. Serve quello script, con il campo `altoparlanti` |
| Telefono, orologio e tablet con l'app di Home Assistant | Notifica ad alta priorità |
| Telefonata | La casa ti chiama subito, anche nelle ore di silenzio: "chiamami se la porta resta aperta 10 minuti" |

Home Assistant non può creare le sveglie native di Google Home. Gli Echo con firmware Amazon non sono supportati. Un dispositivo non disponibile all'inizio della chiamata non viene proposto.

- **A un orario**: "ricordami alle 18 di stendere, sull'Echo dello studio", "tra 20 minuti", "domani alle 9", "ogni lunedì alle 8". Lo tiene l'Echo stesso, anche se Home Assistant è spento. Sugli altri dispositivi diventa un'automazione, come sotto.
- **Quando succede qualcosa**: "quando torno a casa ricordami di svuotare la lavatrice, se è ancora piena". Crea un'automazione "⏰ Promemoria · ..." con l'etichetta `ha_voice_call`, quindi la vedi e la elimini dalle regole nell'app. Dopo il primo avviso si elimina da sola, a meno che tu non chieda di ripeterla. Lo stesso vale se a quell'orario la condizione non è vera. L'Echo suona entro 1-2 minuti dall'evento.
- **A un orario, con condizioni**: "domani alle 20 ricordami di chiudere, se la finestra è aperta". Anche questa è un'automazione.

I promemoria non passano da `allowed_services` e non chiedono conferma.

**Azioni programmate**: "spegni la luce tra 20 minuti", "quando esco spegni il clima". Funzionano come i promemoria, con un'automazione "⏳ Azione · ..." che si elimina da sola. Valgono solo i servizi in `allowed_services`. Le azioni critiche (serratura, allarme, cancello, garage, e i `critical_domains` come le tapparelle) non si possono programmare, perché quando scattano nessuno può confermare.

**Elencare e cancellare**: "che promemoria ho?", "cancella quello delle 18". Comprende anche i promemoria e le sveglie messi sugli Echo in altri modi, ma mai le altre automazioni di casa.

## Altre domande in chiamata

| Domanda | Cosa serve |
|---|---|
| "Che tempo fa domani?" | Un'entità `weather` visibile |
| "Che impegni ho questa settimana?" | Un'entità `calendar` visibile |
| "Cosa c'è nella lista della spesa?" | Un'entità `todo` visibile |
| "Da quanto è aperta la porta?", "Quando si è aperta ieri?" | L'entità visibile. Lo storico copre al massimo 7 giorni per domanda |
| "Chi c'è sul pianerottolo?" | Una `camera` visibile e un'entità `ai_task`. **L'immagine viene inviata al servizio AI dietro `ai_task`** (per esempio Google): rendi visibili solo le telecamere per cui ti va bene |

"Visibile" vuol dire esposta ad Assist, oppure con l'etichetta **Chiamata: visibile** (creala in Impostazioni → Aree, etichette e zone, e assegnala alle entità). L'etichetta serve per ciò che non vuoi comandare parlando agli Echo o ad altri assistenti di casa, come serratura e allarme. L'AI non legge mai `input_text` e `text`, nemmeno con l'etichetta, perché possono contenere codici.

## Sentinel: quando la casa ti chiama da sola

Il Sentinel guarda gli stati di Home Assistant e, quando trova un problema, invia da solo una richiesta di chiamata. Passa dallo stesso meccanismo delle regole (livelli, ore di silenzio, anti-spam, chiusura automatica quando il problema rientra). Se il problema riguarda un climatizzatore o un termosifone, in chiamata puoi chiedere di spegnerlo anche senza `climate.turn_off` in `allowed_services`: vale solo per i dispositivi segnalati. Per il resto non propone azioni, e "Gestisci tu" non esegue nulla. Nella cronologia il contesto inizia con `[Sentinel · <rilevatore>]`, così sai perché ha chiamato.

| Rilevatore (`id`) | Quando scatta | Livello |
|---|---|---|
| Finestra aperta con clima acceso (`window_open_climate`) | Finestra o porta aperta da più di `sentinel_window_open_min` minuti con un climatizzatore o un termosifone in uso acceso nella stessa area | normale |
| Casa vuota con cose accese (`away_left_on`) | Nessuna `person` è in stato `home` da più di 10 minuti (anche le zone con nome, come "Lavoro", contano come fuori) e restano accesi climatizzatori, termosifoni in uso, luci, garage/cancello aperti o prese con consumo oltre `sentinel_high_power_w` | normale |
| Allarme sicurezza (`safety_alarm`) | Sensore di acqua, fumo, gas, monossido o sicurezza attivo, sirena accesa, allarme scattato. Subito, senza attesa e senza filtro AI | urgente |
| Porta aperta di notte (`door_open_night`) | Porta, garage o cancello aperti da più di `sentinel_door_night_min` minuti nelle ore di silenzio | normale |
| Dispositivo critico non disponibile (`critical_unavailable`) | Allarme, serratura, valvola o sensore acqua/fumo/gas non disponibile da più di `sentinel_unavailable_min` minuti | normale |
| Batteria scarica (`low_battery`) | Batteria sotto `sentinel_battery_pct`% su un dispositivo critico (come sopra) | info |

Climatizzatori e termosifoni sono entità `climate`, ma sistemi diversi: è un climatizzatore chi ha `cool` o `heat_cool` tra i suoi `hvac_modes`, altrimenti è un termosifone. Se `input_select.stato_clima` è su "Freddo" la casa usa i climatizzatori (anche per scaldare) e il Sentinel non segnala i termosifoni, anche se risultano in `heat`. Con un altro valore, o se l'entità non esiste, segnala entrambi. Anche l'AI in chiamata conosce la differenza: "spegni il clima" agisce sui climatizzatori.

Senza nessuna `person` i rilevatori "casa vuota" restano spenti; un rilevatore senza entità corrispondenti non fa nulla. "Casa vuota" avvisa una sola volta per uscita: torna attivo solo quando qualcuno rientra.

| Opzione | Default | Significato |
|---|---|---|
| `sentinel_enabled` | `true` | `false` spegne tutto il Sentinel |
| `sentinel_disabled_detectors` | `[]` | Lista di `id` da spegnere, ad esempio `[low_battery]` |
| `sentinel_window_open_min` | `15` | Minuti di finestra aperta |
| `sentinel_door_night_min` | `10` | Minuti di porta aperta di notte |
| `sentinel_unavailable_min` | `30` | Minuti di dispositivo non disponibile |
| `sentinel_battery_pct` | `10` | Soglia batteria (%) |
| `sentinel_high_power_w` | `200` | Consumo (W) oltre cui una presa conta come "accesa" |
| `sentinel_llm_per_hour` | `20` | Valutazioni AI all'ora. `0` spegne il filtro AI: ogni caso passa col livello del rilevatore |
| `sentinel_max_calls_per_week` | `2` | Tetto settimanale di richieste Sentinel di livello normale (chiamate o no) |

- **Tetto settimanale**: oltre `sentinel_max_calls_per_week` richieste Sentinel di livello normale in 7 giorni (conta le richieste inviate, anche se non sono diventate chiamate), le successive arrivano come sola notifica (livello info), senza chiamata. Le urgenti non sono mai limitate.
- **Non segnalare più**: nella notifica silenzia quello specifico caso (la sua `dedupe_key`, ad esempio quella finestra), non l'intero rilevatore. Per spegnere un rilevatore usa `sentinel_disabled_detectors`.
- **Filtro AI**: prima di chiamare, un LLM di testo (Gemini gratuito con `google_api_key`, altrimenti OpenAI) conferma o scarta il caso, può abbassarne il livello e scrive il contesto, tenendo conto dei casi che hai già ignorato e delle automazioni che gestiscono ogni entità coinvolta (ad esempio un'automazione che mette i termostati in eco quando esci: allora il clima acceso non è un problema). Le regole create dall'app non contano: sono avvisi, non gestiscono il dispositivo. Le batterie scariche (solo notifica) e gli allarmi di sicurezza non passano dal filtro. Se manca l'LLM, la quota oraria è finita o la chiamata fallisce (20 s), il caso passa comunque col livello del rilevatore: meglio una notifica in più che un problema perso.
- **Etichetta "Sentinel: ignora"**: un'entità con questa etichetta di Home Assistant non viene più segnalata dal Sentinel, né come problema né tra le cose accese (ad esempio il sensore della porta della lavastoviglie). Puoi metterla e toglierla dall'app in Impostazioni → "Sentinel: entità ignorate", o da Home Assistant. La schermata mostra solo le entità che l'etichetta può silenziare: porte, finestre, clima, luci, prese con misura di consumo, garage e cancelli.
- **La sicurezza non si silenzia**: sensori di acqua, fumo, gas, monossido e sicurezza, sirene, allarmi, serrature e valvole sono sempre controllati, anche con l'etichetta. Per un singolo falso allarme usa "Non segnalare più" nella notifica. Anche le `person` con l'etichetta contano sempre per capire se la casa è vuota.

## Sviluppo

```
cd backend
uv run -p 3.12 pytest -q
```
