"""Call lifecycle: ringing -> active -> final status, one call at a time."""
import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import WebSocket

from hacall.auth import consume_call_token, new_call_token
from hacall.bot import OUTGOING_TITLE, Deps, _fallback_for, actions_note, run_call
from hacall.push import incoming_call_payload
from hacall.requests import CallRequest, Link
from hacall.settings import get_profile, profile_problems
from hacall.store import CallRecord
from hacall.tools import AllowedAction, CallScope, check_actions

log = logging.getLogger(__name__)

NO_ANSWER_TIMEOUT = 60.0
CALL_TOKEN_TTL = 120.0
# An outgoing call does not ring: the app connects at once. This only frees the slot if it never does.
OUTGOING_CONNECT_TIMEOUT = CALL_TOKEN_TTL
OUTGOING_CONTEXT = ("Dario sta chiamando casa di sua iniziativa: non c'è nessuna segnalazione. "
                    "Rispondi come l'assistente di casa che alza la cornetta (per esempio \"Ciao Dario, dimmi\") "
                    "e chiedigli di cosa ha bisogno; non inventare un motivo della chiamata.")
END_EVENT = "ha_voice_call_ended"
# run_call end reason -> final call status
FINAL_STATUS = {"completed": "completed", "user": "completed", "timeout": "completed",
                "no_answer": "no_answer", "dropped": "dropped", "failed": "failed", "error": "failed"}


class CallService:
    def __init__(self, deps: Deps, no_answer_timeout: float = NO_ANSWER_TIMEOUT):
        self.deps = deps
        self._timeout = no_answer_timeout
        self._active: str | None = None  # the single call slot
        # Ringing calls' no-answer timers. Popping one claims the ringing -> next transition,
        # so the timer, the WS and decline can never both win it.
        self._timers: dict[str, asyncio.Task] = {}
        self._scopes: dict[str, CallScope] = {}
        self._request_ids: dict[str, list[str]] = {}
        # async (call_id, final status, request_ids) after a call ends; Escalation sets it
        self.on_call_end: Callable[[str, str, list[str]], Awaitable[None]] | None = None

    async def recover(self) -> None:
        """Calls left ringing/active by a previous process can never finish: fail them."""
        for call in await self.deps.store.calls_with_status("ringing", "active"):
            await self.deps.store.update_call(call.call_id, status="failed", ended_at=time.time(),
                                              end_reason="restart")

    def close(self) -> None:
        for t in self._timers.values():
            t.cancel()
        self._timers.clear()

    async def start_call(self, title: str, context: str, entities: list[str],
                         allowed_actions: list[AllowedAction], persona_id: str | None,
                         voice_profile: str | None, level: str = "urgente",
                         request_ids: list[str] = [], links: list[Link] = []) -> str:
        pusher = self.deps.pusher
        if pusher is None:
            raise RuntimeError("push_unavailable")
        payload, tokens = await self._open(title, context, entities, allowed_actions, persona_id, voice_profile,
                                           level, request_ids, links, self._timeout, push=True)
        for bad in await pusher.send_incoming_call(tokens, payload):
            await self.deps.store.drop_fcm_token(bad)
        return payload["call_id"]

    async def start_outgoing(self, persona_id: str | None, voice_profile: str | None) -> dict[str, str]:
        """Dario calls home: no push, no ringing; the app opens /ws/call with the returned fields."""
        payload, _ = await self._open(OUTGOING_TITLE, OUTGOING_CONTEXT, [], [], persona_id, voice_profile,
                                      "normale", [], [], OUTGOING_CONNECT_TIMEOUT, push=False)
        return {k: v for k, v in payload.items() if k != "type"}

    async def _open(self, title: str, context: str, entities: list[str], allowed_actions: list[AllowedAction],
                    persona_id: str | None, voice_profile: str | None, level: str, request_ids: list[str],
                    links: list[Link], timeout: float, push: bool) -> tuple[dict[str, str], list[str]]:
        """Create the ringing call record and claim the slot; returns the call payload and FCM tokens."""
        store, settings = self.deps.store, self.deps.settings
        if voice_profile and voice_profile not in {p.name for p in settings.voice_profiles}:
            raise ValueError("unknown_voice_profile")
        if self._active:
            raise RuntimeError("busy")
        call_id = uuid.uuid4().hex
        self._active = call_id  # taken before any await: no second call can slip in
        try:
            tokens = await store.fcm_tokens() if push else []
            if push and not tokens:
                raise RuntimeError("no_device")
            persona = (await store.get_persona(persona_id) if persona_id else None) or await store.default_persona()
            try:
                profile = get_profile(settings, voice_profile or (persona and persona.voice_profile))
            except KeyError:
                profile = get_profile(settings, None)
            # nobody rings to hear "ai_unavailable" later: an outgoing call fails up front
            if not push and profile_problems(settings, profile) and _fallback_for(settings, profile) is None:
                raise RuntimeError("ai_unavailable")
            token, token_hash = new_call_token()
            now = time.time()
            pid = persona.id if persona else None  # never store or push an unknown id
            await store.create_call(CallRecord(
                call_id=call_id, title=title, context=context, persona_id=pid, voice_profile=profile.name,
                status="ringing", call_token_hash=token_hash, token_expires_at=now + CALL_TOKEN_TTL,
                token_used=False, created_at=now, answered_at=None, ended_at=None, end_reason=None))
        except BaseException:
            self._active = None
            raise
        self._scopes[call_id] = CallScope(entities=entities, allowed_actions=allowed_actions, outgoing=not push)
        self._request_ids[call_id] = list(request_ids)
        self._timers[call_id] = asyncio.create_task(self._no_answer(call_id, timeout))
        return incoming_call_payload(call_id, token, title, pid or "", level, int(now * 1000), links), tokens

    async def add_to_call(self, call_id: str, request: CallRequest) -> bool:
        """Merge a new request into the ringing or active call; False if it is neither.

        Ringing: the stored context and the scope grow, run_call reads both at answer. Active:
        the running bot also gets a note; its ToolPolicy shares the scope.
        """
        scope = self._scopes.get(call_id)
        if scope is None:
            return False
        check_actions(request.allowed_actions)  # before any change: a bad action would fail the call
        scope.entities += request.entities
        scope.allowed_actions += request.allowed_actions
        self._request_ids.setdefault(call_id, []).append(request.id)  # on_call_end reports it too
        note = f"Nuova segnalazione: {request.title}. {request.context}"
        call = await self.deps.store.get_call(call_id)
        await self.deps.store.update_call(call_id, context="\n".join(filter(None, (call.context, note))))
        if call_id not in self._timers:  # answered
            note = "\n".join(filter(None, (note, actions_note(request.allowed_actions))))
            scope.notes.append(f"({note})")
            if scope.inject:
                await scope.inject(f"({note})")
        return True

    async def decline(self, call_id: str, reason: str) -> bool:
        """App declined a ringing call (reason "rejected" | "no_answer"); False if not ringing."""
        timer = self._timers.pop(call_id, None)
        if timer is None:
            return False
        timer.cancel()
        await self._end(call_id, reason, reason)
        return True

    async def handle_ws(self, websocket: WebSocket, call_id: str, token: str) -> None:
        await websocket.accept()
        try:
            call = await consume_call_token(self.deps.store, call_id, token, time.time())
        except PermissionError:
            await websocket.close(4401)
            return
        # claim only a ringing call: popping first could orphan a live timer and leak the slot
        timer = self._timers.pop(call_id, None) if call.status == "ringing" else None
        if timer is None:
            await websocket.close(4409)
            return
        timer.cancel()
        call = await self.deps.store.get_call(call_id)  # an add_to_call during the token check grew the context
        reason = "failed"
        try:
            await self.deps.store.update_call(call_id, status="active", answered_at=time.time())
            reason = await run_call(websocket, call, self.deps, self._scopes[call_id])
        except Exception:
            log.exception("call %s failed", call_id)
        finally:
            # shielded: a server shutdown cancelling the handler must still close the record
            # run_call leaves the profile it actually used (maybe the fallback) in call.voice_profile
            await asyncio.shield(self._end(call_id, FINAL_STATUS.get(reason, "failed"), reason,
                                           voice_profile=call.voice_profile))

    async def _no_answer(self, call_id: str, timeout: float) -> None:
        await asyncio.sleep(timeout)
        if self._timers.pop(call_id, None) is not None:
            await self._end(call_id, "no_answer", "no_answer")

    async def _end(self, call_id: str, status: str, reason: str, **fields) -> None:
        if self._active == call_id:
            self._active = None
        self._scopes.pop(call_id, None)
        request_ids = self._request_ids.pop(call_id, [])
        store = self.deps.store
        await store.update_call(call_id, status=status, ended_at=time.time(), end_reason=reason, **fields)
        call = await store.get_call(call_id)
        summary = "\n".join(f"{t.role}: {t.text}" for t in (await store.transcript(call_id))[-5:])
        try:
            await self.deps.ha.fire_event(END_EVENT, {"call_id": call_id, "title": call.title,
                                                      "status": status, "end_reason": reason,
                                                      "voice_profile": call.voice_profile,
                                                      "summary": summary})
        except Exception as e:
            log.error("could not fire %s for call %s: %s", END_EVENT, call_id, e)
        if self.on_call_end:
            try:
                await self.on_call_end(call_id, status, request_ids)
            except Exception:
                log.exception("on_call_end failed for call %s", call_id)
