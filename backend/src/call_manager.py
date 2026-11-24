"""Call Session state container and Call Manager session registry."""

import asyncio
from datetime import datetime, timezone
import time
from typing import Any, Dict, List, Optional
import uuid
from fastapi import WebSocket

from src.action_executor import ActionExecutor
from src.ha_client import HAClientBase
from src.models import CallRecord, CallStatus, Priority


class CallSession:
    """State container for an individual voice call session."""

    def __init__(
        self,
        call_id: str,
        rule_id: Optional[str] = None,
        rule_name: Optional[str] = None,
        priority: Priority = Priority.MEDIUM,
        initial_prompt: Optional[str] = None,
        ai_provider: Optional[str] = "gemini",
        ha_client: Optional[HAClientBase] = None,
    ):
        self.call_id = call_id
        self.rule_id = rule_id
        self.rule_name = rule_name
        self.priority = priority
        self.initial_prompt = initial_prompt
        self.ai_provider = ai_provider

        self.status: CallStatus = CallStatus.TRIGGERED
        self.created_at = datetime.now(timezone.utc)
        self.start_time: Optional[datetime] = None
        self.end_time: Optional[datetime] = None

        self.websocket: Optional[WebSocket] = None
        self.transcripts: List[Dict[str, Any]] = []
        self.actions_executed: List[Dict[str, Any]] = []
        self.error_message: Optional[str] = None

        if ha_client:
            self.action_executor: Optional[ActionExecutor] = ActionExecutor(ha_client)
        else:
            self.action_executor = None

    def attach_websocket(self, websocket: WebSocket) -> None:
        """Attach active WebSocket connection to session."""
        self.websocket = websocket
        self.status = CallStatus.CONNECTED
        if not self.start_time:
            self.start_time = datetime.now(timezone.utc)

    async def send_json(self, frame: Dict[str, Any]) -> None:
        """Send JSON control frame over WebSocket if connected."""
        if self.websocket:
            await self.websocket.send_json(frame)

    async def send_audio_chunk(self, chunk: bytes) -> None:
        """Send binary PCM audio chunk over WebSocket if connected."""
        if self.websocket:
            await self.websocket.send_bytes(chunk)

    def add_transcript(self, sender: str, text: str, is_final: bool = True) -> Dict[str, Any]:
        """Record a transcript line in the session log."""
        record = {
            "sender": sender,
            "text": text,
            "is_final": is_final,
            "timestamp": int(time.time() * 1000),
        }
        self.transcripts.append(record)
        return record

    def record_action(self, service: str, status: str, result: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Record an executed action in the session log."""
        record = {
            "service": service,
            "status": status,
            "result": result or {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.actions_executed.append(record)
        return record

    def to_call_record(self) -> CallRecord:
        """Convert session state into a persistent CallRecord."""
        duration = 0
        if self.start_time:
            end = self.end_time or datetime.now(timezone.utc)
            duration = max(0, int((end - self.start_time).total_seconds()))

        return CallRecord(
            call_id=self.call_id,
            rule_id=self.rule_id,
            rule_name=self.rule_name,
            priority=self.priority,
            status=self.status,
            start_time=self.start_time,
            end_time=self.end_time,
            duration_seconds=duration,
            transcripts=self.transcripts,
            actions_executed=self.actions_executed,
            error_message=self.error_message,
        )


class CallManager:
    """Thread-safe manager for active call sessions and history."""

    def __init__(self):
        self._sessions: Dict[str, CallSession] = {}
        self._history: List[CallRecord] = []
        self._lock = asyncio.Lock()

    async def create_session(
        self,
        call_id: Optional[str] = None,
        rule_id: Optional[str] = None,
        rule_name: Optional[str] = None,
        priority: Priority = Priority.MEDIUM,
        initial_prompt: Optional[str] = None,
        ai_provider: Optional[str] = "gemini",
        ha_client: Optional[HAClientBase] = None,
    ) -> CallSession:
        """Create and register a new call session."""
        async with self._lock:
            cid = call_id or str(uuid.uuid4())
            session = CallSession(
                call_id=cid,
                rule_id=rule_id,
                rule_name=rule_name,
                priority=priority,
                initial_prompt=initial_prompt,
                ai_provider=ai_provider,
                ha_client=ha_client,
            )
            self._sessions[cid] = session
            return session

    def get_session(self, call_id: str) -> Optional[CallSession]:
        """Retrieve active session by call ID."""
        return self._sessions.get(call_id)

    def get_active_sessions(self) -> List[CallSession]:
        """Return all currently active call sessions."""
        return list(self._sessions.values())

    def get_history(self, limit: int = 50, offset: int = 0) -> List[CallRecord]:
        """Retrieve call history paginated with most recent first."""
        return self._history[offset : offset + limit]

    async def end_session(
        self,
        call_id: str,
        reason: str = "completed",
        error_message: Optional[str] = None,
    ) -> Optional[CallRecord]:
        """End an active session and move it into history."""
        async with self._lock:
            session = self._sessions.pop(call_id, None)
            if not session:
                return None

            session.end_time = datetime.now(timezone.utc)
            session.error_message = error_message
            if reason == "error":
                session.status = CallStatus.FAILED
            elif reason in ("rejected", "user_hangup"):
                session.status = CallStatus.COMPLETED
            elif reason in ("timeout", "missed"):
                session.status = CallStatus.MISSED
            else:
                session.status = CallStatus.COMPLETED

            record = session.to_call_record()
            self._history.insert(0, record)  # most recent first
            return record

    async def check_unanswered_timeouts(self, max_age_seconds: float = 30.0) -> List[str]:
        """Check and expire sessions that remained unanswered for max_age_seconds."""
        now = datetime.now(timezone.utc)
        timed_out_ids = []
        async with self._lock:
            for cid, session in list(self._sessions.items()):
                if session.websocket is None:
                    elapsed = (now - session.created_at).total_seconds()
                    if elapsed >= max_age_seconds:
                        timed_out_ids.append(cid)

        for cid in timed_out_ids:
            await self.end_session(cid, reason="timeout")
        return timed_out_ids

    def clear(self) -> None:
        """Reset all sessions and history."""
        self._sessions.clear()
        self._history.clear()
