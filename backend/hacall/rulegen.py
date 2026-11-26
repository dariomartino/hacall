"""Rule generator: Italian text -> HA automation that only fires ha_voice_call_request."""
import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import yaml
from google import genai
from google.genai import errors, types
from openai import AsyncOpenAI

from hacall import automations
from hacall.ha import HAClient
from hacall.requests import parse_request
from hacall.settings import Settings

log = logging.getLogger(__name__)
GEMINI_RULES_MODEL = "gemini-flash-latest"
GEMINI_FALLBACK_MODEL = "gemini-flash-lite-latest"  # fast, rarely overloaded on the free tier
GEMINI_PRIMARY_TIMEOUT = 25.0
OPENAI_RULES_MODEL = "gpt-5-mini"
EVENT = "ha_voice_call_request"
LLM_TIMEOUT = 90.0
TRIGGER_TYPES = {"state", "numeric_state", "time", "time_pattern", "sun", "zone", "template", "event"}
OWN_EVENTS = {EVENT, "ha_voice_call_ended"}
REQUEST_KEYS = ("title", "context", "level", "entities", "allowed_actions", "resolved_when")


class RuleError(Exception):
    def __init__(self, message_it: str):
        super().__init__(message_it)
        self.message_it = message_it


class TextLLM(Protocol):
    async def json(self, system: str, user: str) -> dict: ...


def _as_dict(text: str | None) -> dict:
    d = json.loads(text or "")  # JSONDecodeError is a ValueError: retried by the caller
    if not isinstance(d, dict):
        raise ValueError("la risposta JSON non è un oggetto")
    return d


class GeminiTextLLM:
    def __init__(self, api_key: str, model: str = GEMINI_RULES_MODEL):
        self._client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})  # v1 (the SDK default) lacks the Live and -latest models
        self._model = model

    async def _call(self, model: str, system: str, user: str):
        return await self._client.aio.models.generate_content(
            model=model, contents=user,
            config=types.GenerateContentConfig(system_instruction=system,
                                               response_mime_type="application/json"))

    async def json(self, system: str, user: str) -> dict:
        if self._model != GEMINI_FALLBACK_MODEL:
            try:
                r = await asyncio.wait_for(self._call(self._model, system, user), GEMINI_PRIMARY_TIMEOUT)
                return _as_dict(r.text)
            except (TimeoutError, errors.ServerError) as e:  # overloaded (503) or too slow
                log.warning("rules model %s unavailable (%s), using %s", self._model,
                            getattr(e, "code", type(e).__name__), GEMINI_FALLBACK_MODEL)
            except errors.ClientError as e:
                if e.code != 429:  # quota: try the lighter model; other 4xx are real errors
                    raise
                log.warning("rules model %s rate-limited, using %s", self._model, GEMINI_FALLBACK_MODEL)
        r = await self._call(GEMINI_FALLBACK_MODEL, system, user)
        return _as_dict(r.text)


class OpenAITextLLM:
    def __init__(self, api_key: str, model: str = OPENAI_RULES_MODEL):
        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model

    async def json(self, system: str, user: str) -> dict:
        r = await self._client.chat.completions.create(
            model=self._model, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        return _as_dict(r.choices[0].message.content)


def build_text_llm(settings: Settings) -> TextLLM | None:
    if settings.google_api_key:
        return GeminiTextLLM(settings.google_api_key, settings.rules_model or GEMINI_RULES_MODEL)
    if settings.openai_api_key:
        return OpenAITextLLM(settings.openai_api_key, settings.rules_model or OPENAI_RULES_MODEL)
    return None


@dataclass
class Draft:
    id: str
    text: str
    summary: str
    alias: str
    automation: dict
    yaml: str
    created_at: float


class DraftStore:
    def __init__(self, ttl: float = 1800, max_items: int = 20):
        self.ttl, self.max_items = ttl, max_items
        self._items: dict[str, Draft] = {}  # insertion order = age

    def _prune(self) -> None:
        now = time.time()
        for k in [k for k, d in self._items.items() if now - d.created_at > self.ttl]:
            del self._items[k]

    def put(self, d: Draft) -> None:
        self._prune()
        self._items[d.id] = d
        while len(self._items) > self.max_items:
            del self._items[next(iter(self._items))]

    def get(self, id: str) -> Draft | None:
        self._prune()
        return self._items.get(id)

    def pop(self, id: str) -> Draft | None:
        self._prune()
        return self._items.pop(id, None)


SYSTEM = """Sei l'assistente che traduce in automazioni Home Assistant le regole che Dario descrive in italiano.
L'automazione, quando scatta, chiede al sistema di avvisare o chiamare Dario. Tu scrivi SOLO trigger, condizioni e la richiesta; le azioni le aggiunge il sistema.

Rispondi SOLO con un oggetto JSON:
{"alias": str (nome breve italiano),
 "summary": str (1-3 frasi italiane chiare: quando scatta e cosa succede),
 "triggers": [...], "conditions": [...],
 "request": {"title": str (italiano, max 120 caratteri),
             "context": str (italiano, max 2000: cosa è successo e cosa Dario può fare),
             "level": "info"|"normale"|"urgente",
             "entities": [entity_id da leggere durante la chiamata],
             "allowed_actions": [{"service": "dominio.servizio", "entity_id": str, "data": {}, "auto_ok": bool}],
             "resolved_when": [{"entity_id": str, "state": str}]}}

Regole:
- Usa SOLO entity_id presenti nel catalogo qui sotto, scritti esattamente. Mai inventarli. Se manca un'entità adatta, scegli la più vicina e dillo nel summary.
- Sintassi HA 2024.10+: triggers: [{"trigger": "state", "entity_id": ..., "to": "on", "for": {"minutes": 10}}], anche "numeric_state" (above/below), "time" (at), "sun" (event, offset). conditions: [{"condition": "state"|"numeric_state"|"time", ...}]; fasce orarie con {"condition": "time", "after": "23:00:00", "before": "07:00:00"} (vale anche a cavallo della mezzanotte), giorni con "weekday". Niente template se non indispensabili. conditions può essere [].
- level: "chiamami subito"/emergenze/allagamenti/fumo => "urgente"; "chiamami" => "normale"; "avvisami"/"notificami"/"fammi sapere" => "info".
- resolved_when solo se la situazione si risolve chiaramente tornando a uno stato (porta chiusa = "off", luce spenta = "off"); altrimenti [].
- allowed_actions solo se utili per risolvere il problema; "data" senza entity_id/target. auto_ok true solo per azioni ovviamente sicure e non critiche (spegnere luci, prese); mai per serrature, allarmi, valvole, tapparelle, cancelli.
- Testi in italiano, rivolti a Dario.

Esempio 1: "chiamami subito se la porta d'ingresso resta aperta più di 10 minuti di notte"
{"alias": "Porta ingresso aperta di notte", "summary": "Di notte (23-7), se la porta d'ingresso resta aperta più di 10 minuti, ti chiamo subito.",
 "triggers": [{"trigger": "state", "entity_id": "binary_sensor.porta_ingresso", "to": "on", "for": {"minutes": 10}}],
 "conditions": [{"condition": "time", "after": "23:00:00", "before": "07:00:00"}],
 "request": {"title": "Porta d'ingresso aperta di notte", "context": "La porta d'ingresso è aperta da più di 10 minuti.", "level": "urgente",
  "entities": ["binary_sensor.porta_ingresso"], "allowed_actions": [], "resolved_when": [{"entity_id": "binary_sensor.porta_ingresso", "state": "off"}]}}

Esempio 2: "avvisami se non c'è nessuno in casa e la luce del soggiorno è accesa"
{"alias": "Luce soggiorno accesa senza nessuno", "summary": "Se la luce del soggiorno è accesa da 5 minuti e non c'è nessuno in casa, ti avviso e posso spegnerla.",
 "triggers": [{"trigger": "state", "entity_id": "light.soggiorno", "to": "on", "for": {"minutes": 5}}],
 "conditions": [{"condition": "numeric_state", "entity_id": "zone.home", "below": 1}],
 "request": {"title": "Luce soggiorno accesa, casa vuota", "context": "Nessuno in casa e la luce del soggiorno è accesa.", "level": "info",
  "entities": ["light.soggiorno"], "allowed_actions": [{"service": "light.turn_off", "entity_id": "light.soggiorno", "auto_ok": true}],
  "resolved_when": [{"entity_id": "light.soggiorno", "state": "off"}]}}
(Gli entity_id degli esempi sono illustrativi: usa quelli del catalogo.)

Ora: {now}
Catalogo (entity_id — nome — area — stato):
{catalog}"""


def _entity_ids(v, key: str | None = None) -> set[str]:
    if isinstance(v, dict):
        return set().union(*(_entity_ids(x, k) for k, x in v.items()))
    if isinstance(v, list):
        return set().union(*(_entity_ids(x, key) for x in v))
    if key in ("entity_id", "entities") and isinstance(v, str):
        return {s.strip().lower() for s in v.split(",") if s.strip()}
    return set()


async def _check(ha: HAClient, d: dict) -> str | None:
    """Italian error for an invalid LLM draft, else None."""
    for k, t in (("alias", str), ("summary", str), ("triggers", list), ("conditions", list), ("request", dict)):
        if not isinstance(d.get(k), t) or (t is not list and not d[k]) or (k == "triggers" and not d[k]):
            return f"campo '{k}' mancante o non valido"
    for t in d["triggers"]:
        kind = t.get("trigger", t.get("platform")) if isinstance(t, dict) else None
        if not isinstance(kind, str) or kind not in TRIGGER_TYPES:
            return (f"tipo di trigger non ammesso: {kind!r}; usa solo "
                    + ", ".join(sorted(TRIGGER_TYPES)))
        ev = t.get("event_type")
        if kind == "event" and OWN_EVENTS & {e for e in (ev if isinstance(ev, list) else [ev]) if isinstance(e, str)}:
            return "un trigger non può usare gli eventi di HA Voice Call (la regola chiamerebbe sé stessa)"
    known = {s["entity_id"] for s in ha.all_states()}
    if unknown := sorted(_entity_ids([d["triggers"], d["conditions"], d["request"]]) - known):
        return "entità inesistenti in Home Assistant: " + ", ".join(unknown)
    try:
        parse_request(d["request"], None, time.time())
    except ValueError as e:
        return f"richiesta non valida ({e})"
    if err := await automations.validate(ha, d["triggers"], d["conditions"]):
        return f"Home Assistant rifiuta trigger o condizioni: {err}"
    return None


async def generate_draft(ha: HAClient, llm: TextLLM, text: str, previous: Draft | None,
                         exposed: set[str] | None) -> Draft:
    catalog = "\n".join(await automations.entity_catalog(ha, exposed))
    system = (SYSTEM.replace("{now}", datetime.now().strftime("%Y-%m-%d %H:%M"))
              .replace("{catalog}", catalog))
    user = f"Regola richiesta: {text}"
    if previous:
        user = (f"Regola precedente: {previous.text}\nBozza precedente:\n{previous.yaml}\n"
                f"Modifica richiesta: {text}\nRispondi con la bozza completa aggiornata.")
    err = ""
    for attempt in range(2):
        msg = user if not attempt else (f"{user}\n\nLa tua risposta precedente era sbagliata: {err}. "
                                        "Correggila e rispondi con il JSON completo.")
        try:
            d = await asyncio.wait_for(llm.json(system, msg), LLM_TIMEOUT)
        except ValueError as e:
            err = f"JSON non valido ({e})"
            continue
        except Exception as e:  # network, quota, timeout: no point retrying with feedback
            # provider errors carry status and reason, never the key (it travels in a header)
            log.warning("rules LLM failed: %s %s: %.300s", type(e).__name__, getattr(e, "code", ""), e)
            raise RuleError("il servizio che scrive le regole non risponde, riprova più tardi") from None
        if isinstance(d.get("request"), dict):  # unknown request keys never reach event_data
            d["request"] = {k: d["request"][k] for k in REQUEST_KEYS if k in d["request"]}
        if not (err := await _check(ha, d)):
            break
    else:
        raise RuleError(f"non riesco a creare la regola: {err}")
    automation = {"alias": d["alias"], "description": d["summary"], "triggers": d["triggers"],
                  "conditions": d["conditions"], "actions": [{"event": EVENT, "event_data": d["request"]}],
                  "mode": "single"}
    combined = f"{previous.text}; {text}" if previous else text
    return Draft(uuid.uuid4().hex, combined, d["summary"], d["alias"], automation,
                 yaml.safe_dump(automation, allow_unicode=True, sort_keys=False), time.time())
