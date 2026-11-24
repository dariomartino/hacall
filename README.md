# HA Voice Call

Add-on per Home Assistant che ti **chiama sul telefono** (chiamata vera, con squillo) e ti fa parlare con un assistente AI vocale in tempo reale (OpenAI Realtime). L'assistente può leggere e controllare la casa tramite Home Assistant. Il backend è FastAPI + Pipecat; l'app Android (cartella `android/`) riceve la push, squilla e porta l'audio.

## Installazione dell'add-on (locale)

1. Copia la cartella `backend/` in `/addons/ha_voice_call` sul tuo Home Assistant (via Samba: share `addons`, oppure via SSH). Il contenuto di `backend/` deve stare direttamente dentro `ha_voice_call` (lì ci sono `config.yaml` e `Dockerfile`). Non copiare `.venv`.
2. In Home Assistant: Impostazioni → Add-on → Add-on Store → ⋮ (in alto a destra) → **Controlla aggiornamenti**.
3. In fondo alla pagina compare "Add-on locali" → **HA Voice Call** → Installa. Il primo build scarica le dipendenze e richiede qualche minuto.
4. Compila le opzioni (sotto), poi Avvia. `openai_api_key` va inserita prima dell'avvio: se è vuota Home Assistant rifiuta di avviare l'add-on.

## Opzioni

| Opzione | Significato |
|---|---|
| `public_url` | URL pubblico del backend, es. `https://call.casadario.ovh` (l'app lo usa per il WebSocket audio) |
| `openai_api_key` | Chiave API OpenAI (segreto) |
| `voice_profiles` | Lista di profili voce |
| `default_voice_profile` | Nome del profilo usato di default (deve esistere in `voice_profiles`) |
| `critical_domains` | Domini che chiedono conferma vocale prima dell'azione (default: `lock`, `alarm_control_panel`, `valve`, `cover`) |
| `readable_domains` | Domini aggiuntivi leggibili dall'AI |
| `allowed_services` | Servizi HA che l'AI può chiamare, formato `dominio.servizio` |
| `pairing_code` | Codice di associazione app; se vuoto ne viene generato uno di 8 cifre e salvato |
| `firebase_credentials_path` | Default `/config/firebase.json`, di norma non va toccato |

Esempio:

```yaml
public_url: "https://call.casadario.ovh"
openai_api_key: "<la tua chiave OpenAI>"
voice_profiles:
  - name: "marin"
    type: "openai_realtime"
    model: "gpt-realtime"
    voice: "marin"
default_voice_profile: "marin"
allowed_services:
  - light.turn_on
  - light.turn_off
  - climate.set_temperature
readable_domains:
  - sensor
  - binary_sensor
```

## Firebase (notifiche push)

Serve il file JSON del service account Firebase (Console Firebase → Impostazioni progetto → Account di servizio → Genera nuova chiave privata).

- Percorso sull'host per un add-on locale: `/addon_configs/local_ha_voice_call/firebase.json` (raggiungibile via Samba, share `addon_configs`)
- Percorso nel container: `/config/firebase.json` (è il default di `firebase_credentials_path`)

Il file deve chiamarsi esattamente `firebase.json`. Riavvia l'add-on dopo averlo copiato. Se manca, il backend parte lo stesso ma le chiamate di prova rispondono 503 `push_unavailable` (vedi l'errore nel log).

## Hostname cloudflared

Nel tunnel cloudflared aggiungi l'hostname pubblico:

- `call.casadario.ovh` → `http://local-ha-voice-call:8000`

Se l'hostname interno non risolve (cloudflared non gira come add-on o su un'altra rete), usa l'IP di casa:

- `call.casadario.ovh` → `http://<IP HA>:8000`

Poi imposta `public_url` a `https://call.casadario.ovh`.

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

## Sviluppo

```
cd backend
uv run -p 3.12 pytest -q
```
