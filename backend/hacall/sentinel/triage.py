"""Sentinel triage: a cheap text-LLM pass that confirms or discards a candidate and writes the call context.
Fails open: no LLM, budget exhausted, error or timeout -> the candidate passes unchanged."""
import asyncio
import json
import logging
import time
from collections import deque
from dataclasses import replace
from datetime import datetime

from hacall.requests import LEVEL_RANK
from hacall.rulegen import GEMINI_PRIMARY_TIMEOUT, TextLLM
from hacall.sentinel.detectors import LABELS, Candidate

log = logging.getLogger(__name__)
TIMEOUT = GEMINI_PRIMARY_TIMEOUT + 20  # a slow primary model times out, then the fallback model needs its turn
MAX_CONTEXT = 500
HOUR = 3600
SYSTEM = """Sei il filtro della Sentinella di una casa con Home Assistant.
Ricevi un possibile problema rilevato da una regola automatica, lo stato delle entità coinvolte, l'ora
e alcuni esempi passati dello stesso tipo che Dario ha ignorato (falsi allarmi).
Decidi se vale la pena avvisare Dario. Scarta i casi simili agli esempi ignorati o chiaramente innocui.
Rispondi solo con JSON: {"confirm": true|false, "level": "info"|"normale"|"urgente", "context": "..."}.
"context" è un breve testo in italiano (massimo 500 caratteri) che l'assistente vocale userà in chiamata
per spiegare a Dario cosa succede e cosa potrebbe fare."""


class Triage:
    def __init__(self, llm: TextLLM | None, per_hour: int, now=time.time):
        self.llm, self.per_hour, self._now = llm, per_hour, now
        self._calls: deque[float] = deque()  # LLM call times in the last hour

    async def review(self, c: Candidate, states: dict, negatives: list[str]) -> Candidate | None:
        if self.llm is None or c.detector == "safety_alarm":
            return c
        now = self._now()
        while self._calls and self._calls[0] <= now - HOUR:
            self._calls.popleft()
        if len(self._calls) >= self.per_hour:
            log.info("sentinel triage budget exhausted, %s passes untriaged", c.detector)
            return c
        self._calls.append(now)
        try:
            d = await asyncio.wait_for(self.llm.json(SYSTEM, self._user(c, states, negatives, now)), TIMEOUT)
            if not isinstance(d, dict):
                raise ValueError("triage reply is not an object")
        except Exception as e:  # fail open; the message never carries keys
            log.warning("sentinel triage failed (%s), %s passes untriaged", type(e).__name__, c.detector)
            return c
        if d.get("confirm") is False:
            return None
        level = d.get("level")
        if not isinstance(level, str) or level not in LEVEL_RANK or LEVEL_RANK[level] > LEVEL_RANK[c.level]:
            level = c.level  # never above the detector level
        ctx = d.get("context")
        ctx = ctx.strip()[:MAX_CONTEXT] if isinstance(ctx, str) and ctx.strip() else c.context
        return replace(c, level=level, context=ctx)

    @staticmethod
    def _user(c: Candidate, states: dict, negatives: list[str], now: float) -> str:
        st = {e: {"state": s.get("state"), "attributes": s.get("attributes", {}),
                  "last_changed": s.get("last_changed")} for e, s in states.items()}
        neg = "\n".join(f"- {n}" for n in negatives) or "(nessuno)"
        return (f"Ora: {datetime.fromtimestamp(now):%Y-%m-%d %H:%M (%A)}\n"
                f"Regola: {c.detector} ({LABELS[c.detector]}), livello massimo {c.level}\n"
                f"Titolo: {c.title}\nDescrizione: {c.context}\n"
                f"Stati: {json.dumps(st, ensure_ascii=False, default=str)}\n"
                f"Esempi ignorati:\n{neg}")
