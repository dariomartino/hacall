"""FastAPI app: pairing, device setup, test call, history, call WebSocket."""
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import yaml

from hacall import auth, automations
from hacall.bot import Deps
from hacall.calls import NO_ANSWER_TIMEOUT, CallService
from hacall.escalation import Escalation, Timings
from hacall.ha import HAAuthError, HAError
from hacall.sentinel.detectors import SentinelConfig, watched
from hacall.sentinel.engine import Sentinel
from hacall.sentinel.registry import IGNORE_LABEL, load_registry, set_ignored
from hacall.sentinel.triage import Triage
from hacall.rulegen import DraftStore, RuleError, build_text_llm, generate_draft
from hacall.reminders import Cleaner
from hacall.settings import profile_problems
from hacall.store import CallRecord, Device, Persona

log = logging.getLogger(__name__)

TEST_TITLE = "Chiamata di prova"
TEST_CONTEXT = "Chiamata di prova richiesta da Dario."
_HIDDEN = {"call_token_hash", "token_expires_at", "token_used"}
MAX_BODY = 64 * 1024
MAX_PERSONAS = 20


class PairBody(BaseModel):
    code: str
    device_name: str


class FcmBody(BaseModel):
    token: str


class TestCallBody(BaseModel):
    persona_id: str | None = None
    voice_profile: str | None = None


class DeclineBody(BaseModel):
    reason: Literal["no_answer", "rejected"]


class RespondBody(BaseModel):
    action: Literal["call", "ignore", "handle", "suppress"]


class PersonaBody(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(max_length=60)
    ai_name: str = Field(max_length=60)
    tone: Literal["informale", "formale"]
    voice_profile: str | None = Field(default=None, max_length=64)
    is_default: bool


class DraftBody(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    previous_draft_id: str | None = Field(default=None, max_length=64)


class CreateRuleBody(BaseModel):
    draft_id: str = Field(max_length=64)


class EnabledBody(BaseModel):
    enabled: bool


class IgnoreBody(BaseModel):
    ignored: bool


class _BodyLimit:
    """Caps request bodies at MAX_BODY: declared size up front, streamed size as it arrives."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > MAX_BODY:
            return await JSONResponse({"detail": "too_large"}, 413)(scope, receive, send)
        seen = 0

        async def limited():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > MAX_BODY:
                raise HTTPException(413, "too_large")  # FastAPI re-raises it from body parsing
            return message

        await self.app(scope, limited, send)


def _public(call: CallRecord) -> dict:
    return {k: v for k, v in asdict(call).items() if k not in _HIDDEN}


def create_app(deps_factory: Callable[[], Awaitable[Deps]],
               no_answer_timeout: float = NO_ANSWER_TIMEOUT) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        deps = await deps_factory()
        service = CallService(deps, no_answer_timeout)
        escalation = Escalation(deps, service, Timings.from_settings(deps.settings))
        cleaner = Cleaner(deps.ha)
        sentinel = None
        try:
            try:
                await deps.ha.start()
            except HAAuthError as e:  # degraded like at runtime: API up, /health reports it
                log.error("HA auth rejected: %s", e)
            await service.recover()
            if deps.pusher is None:
                log.error("push unavailable: calls cannot ring the app")
            await escalation.start()
            app.state.deps, app.state.calls, app.state.escalation = deps, service, escalation
            app.state.drafts, app.state.text_llm = DraftStore(), build_text_llm(deps.settings)
            app.state.sentinel = None
            if deps.settings.sentinel_enabled:
                s = None
                try:
                    triage = Triage(app.state.text_llm, deps.settings.sentinel_llm_per_hour)
                    s = Sentinel(deps, escalation, triage, SentinelConfig.from_settings(deps.settings))
                    await s.start()
                    sentinel = app.state.sentinel = s
                except Exception:
                    log.exception("sentinel failed to start")
                    if s:
                        s.close()
            yield
        finally:
            if sentinel:
                sentinel.close()
            cleaner.close()
            escalation.close()
            service.close()
            try:
                await deps.ha.stop()
            finally:
                await deps.store.close()

    # docs off: the API is reachable through the public tunnel and every route needs auth
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(_BodyLimit)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": "invalid_request"}, 422)

    async def device(request: Request, authorization: Annotated[str | None, Header()] = None) -> Device:
        try:
            return await auth.device_from_header(request.app.state.deps.store, authorization)
        except PermissionError:
            raise HTTPException(401, "unauthorized")

    Dev = Annotated[Device, Depends(device)]

    @app.get("/health")
    async def health(request: Request):
        return {"ok": True, "ha_connected": request.app.state.deps.ha.connected}

    @app.post("/api/pair")
    async def pair(body: PairBody, request: Request):
        deps = request.app.state.deps
        try:
            return {"device_key": await auth.pair(deps.store, deps.settings, body.code, body.device_name)}
        except PermissionError as e:
            raise HTTPException(429 if str(e) == "too_many_attempts" else 401, str(e))

    @app.put("/api/device/fcm-token", status_code=204)
    async def fcm_token(body: FcmBody, dev: Dev, request: Request):
        await request.app.state.deps.store.set_fcm_token(dev.id, body.token)

    @app.put("/api/personas", status_code=204)
    async def personas(body: Annotated[list[PersonaBody], Field(max_length=MAX_PERSONAS)],
                       dev: Dev, request: Request):
        try:
            await request.app.state.deps.store.replace_personas(
                dev.id, [Persona(**p.model_dump()) for p in body])
        except (ValueError, sqlite3.IntegrityError):  # >1 default, duplicate id
            raise HTTPException(400, "invalid_personas")

    @app.get("/api/voice-profiles")
    async def voice_profiles(dev: Dev, request: Request):
        s = request.app.state.deps.settings
        profiles = []
        for p in s.voice_profiles:
            problems = profile_problems(s, p)
            profiles.append({"name": p.name, "type": p.type, "model": p.model or "", "voice": p.voice or "",
                             "available": not problems, "error": "; ".join(problems) or None})
        return {"profiles": profiles, "default": s.default_voice_profile}

    @app.post("/api/calls/test")
    async def test_call(body: TestCallBody, dev: Dev, request: Request):
        try:
            call_id = await request.app.state.calls.start_call(
                TEST_TITLE, TEST_CONTEXT, [], [], body.persona_id, body.voice_profile)
        except ValueError as e:
            raise HTTPException(422, str(e))
        except RuntimeError as e:
            raise HTTPException(503 if str(e) == "push_unavailable" else 409, str(e))
        return {"call_id": call_id}

    @app.post("/api/calls/outgoing")
    async def outgoing_call(body: TestCallBody, dev: Dev, request: Request):
        try:
            return await request.app.state.calls.start_outgoing(body.persona_id, body.voice_profile)
        except ValueError as e:
            raise HTTPException(422, str(e))
        except RuntimeError as e:
            raise HTTPException(503 if str(e) == "ai_unavailable" else 409, str(e))

    @app.post("/api/calls/{call_id}/decline", status_code=204)
    async def decline(call_id: str, body: DeclineBody, dev: Dev, request: Request):
        if not await request.app.state.calls.decline(call_id, body.reason):
            raise HTTPException(409, "not_ringing")

    @app.get("/api/calls")
    async def list_calls(dev: Dev, request: Request, limit: int = 50, offset: int = 0):
        calls = await request.app.state.deps.store.list_calls(min(max(limit, 0), 200), max(offset, 0))
        return [_public(c) for c in calls]

    @app.get("/api/calls/{call_id}")
    async def get_call(call_id: str, dev: Dev, request: Request):
        store = request.app.state.deps.store
        if not (call := await store.get_call(call_id)):
            raise HTTPException(404, "not_found")
        return {**_public(call),
                "transcript": [asdict(t) for t in await store.transcript(call_id)],
                "actions": [asdict(a) for a in await store.actions(call_id)]}

    @app.post("/api/requests/{request_id}/respond")
    async def respond(request_id: str, body: RespondBody, dev: Dev, request: Request):
        if body.action == "call" and request.app.state.deps.pusher is None:
            raise HTTPException(503, "push_unavailable")
        try:
            r = await request.app.state.escalation.respond(request_id, body.action)
        except KeyError:
            raise HTTPException(404, "not_found")
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"status": r.status}

    @app.get("/api/requests")
    async def list_requests(dev: Dev, request: Request, limit: int = 50, offset: int = 0):
        rs = await request.app.state.deps.store.list_requests(min(max(limit, 0), 200), max(offset, 0))
        keys = ("id", "title", "context", "level", "status", "outcome", "created_at", "call_id")
        return [{k: getattr(r, k) for k in keys} for r in rs]

    async def _ha(coro):
        try:
            return await coro
        except HAError:
            raise HTTPException(502, "ha_unavailable")
        except KeyError:  # not a ha_voice_call-labeled automation
            raise HTTPException(404, "not_found")

    @app.post("/api/rules/draft")
    async def rule_draft(body: DraftBody, dev: Dev, request: Request):
        st = request.app.state
        if st.text_llm is None:
            raise HTTPException(503, "rules_llm_unavailable")
        prev = None
        if body.previous_draft_id and not (prev := st.drafts.get(body.previous_draft_id)):
            raise HTTPException(404, "not_found")
        ha = st.deps.ha
        try:
            d = await generate_draft(ha, st.text_llm, body.text, prev, await ha.exposed_entities())
        except RuleError as e:
            raise HTTPException(422, e.message_it)
        except HAError:
            raise HTTPException(502, "ha_unavailable")
        st.drafts.put(d)
        data = d.automation["actions"][0]["event_data"]
        actions = [{"service": a.get("service"), "entity_id": a.get("entity_id"), "auto_ok": bool(a.get("auto_ok"))}
                   for a in data.get("allowed_actions") or []]
        return {"draft_id": d.id, "summary": d.summary, "alias": d.alias, "level": data.get("level", "normale"),
                "yaml": d.yaml, "actions": actions}

    @app.post("/api/rules", status_code=201)
    async def create_rule(body: CreateRuleBody, dev: Dev, request: Request):
        st = request.app.state
        if not (d := st.drafts.pop(body.draft_id)):
            raise HTTPException(404, "not_found")
        try:
            rule = await automations.create_automation(st.deps.ha, d.automation)
        except HAError:
            st.drafts.put(d)  # nothing was created: let the user retry the same draft
            raise HTTPException(502, "ha_unavailable")
        return asdict(rule)

    @app.get("/api/rules")
    async def list_rules(dev: Dev, request: Request):
        return [asdict(r) for r in await _ha(automations.list_rules(request.app.state.deps.ha))]

    @app.get("/api/rules/{rule_id}")
    async def get_rule(rule_id: str, dev: Dev, request: Request):
        ha = request.app.state.deps.ha
        config = await _ha(automations.get_rule_config(ha, rule_id))
        rule = next((r for r in await _ha(automations.list_rules(ha)) if r.id == rule_id), None)
        if rule is None:
            raise HTTPException(404, "not_found")
        return {**asdict(rule), "yaml": yaml.safe_dump(config, allow_unicode=True, sort_keys=False)}

    @app.put("/api/rules/{rule_id}/enabled", status_code=204)
    async def rule_enabled(rule_id: str, body: EnabledBody, dev: Dev, request: Request):
        await _ha(automations.set_enabled(request.app.state.deps.ha, rule_id, body.enabled))

    @app.delete("/api/rules/{rule_id}", status_code=204)
    async def delete_rule(rule_id: str, dev: Dev, request: Request):
        await _ha(automations.delete_rule(request.app.state.deps.ha, rule_id))

    @app.get("/api/sentinel/entities")
    async def sentinel_entities(dev: Dev, request: Request):
        ha = request.app.state.deps.ha
        reg = await _ha(load_registry(ha))
        infos = [reg[e] for e in watched({s["entity_id"]: s for s in ha.all_states()}, reg)
                 if reg[e].registered]  # the PUT cannot label the others
        infos.sort(key=lambda i: (i.area is None, i.area or "", i.name.lower()))
        return [{"entity_id": i.entity_id, "name": i.name, "area": i.area, "domain": i.entity_id.split(".", 1)[0],
                 "device_class": i.device_class, "ignored": IGNORE_LABEL in i.labels} for i in infos]

    @app.put("/api/sentinel/entities/{entity_id}/ignore", status_code=204)
    async def sentinel_ignore(entity_id: str, body: IgnoreBody, dev: Dev, request: Request):
        st = request.app.state
        await _ha(st.sentinel.set_ignored(entity_id, body.ignored) if st.sentinel
                  else set_ignored(st.deps.ha, entity_id, body.ignored, {}))

    @app.websocket("/ws/call/{call_id}")
    async def call_ws(websocket: WebSocket, call_id: str, token: str = ""):
        await websocket.app.state.calls.handle_ws(websocket, call_id, token)

    return app
