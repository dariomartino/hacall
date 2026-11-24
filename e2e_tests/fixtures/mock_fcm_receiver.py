"""Mock FCM Receiver capturing outgoing VoIP push payloads for E2E tests."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass
class FCMIncomingCallMessage:
    call_id: str
    rule_id: str
    title: str
    prompt: str
    priority: str
    timestamp: str
    raw_payload: Dict[str, Any]


class MockFCMReceiver:
    """Captures outgoing FCM VoIP push notifications from the backend."""
    def __init__(self):
        self.received_messages: List[FCMIncomingCallMessage] = []
        self._new_message_event = asyncio.Event()
        self.should_fail: bool = False
        self.registered_tokens: Dict[str, str] = {}

    def register_token(self, token: str, device_name: str = "TestDevice") -> None:
        self.registered_tokens[token] = device_name

    def on_send(self, payload: Dict[str, Any]) -> None:
        """Callback invoked by backend FCM sender when push is dispatched."""
        if self.should_fail:
            raise RuntimeError("FCM Service Unavailable (Simulated Error)")

        data = payload.get("data", payload)
        msg = FCMIncomingCallMessage(
            call_id=str(data.get("call_id", "")),
            rule_id=str(data.get("rule_id", "")),
            title=str(data.get("title", "")),
            prompt=str(data.get("prompt", "")),
            priority=str(data.get("priority", "medium")),
            timestamp=str(data.get("timestamp", datetime.now(timezone.utc).isoformat())),
            raw_payload=payload
        )
        self.received_messages.append(msg)
        self._new_message_event.set()

    async def wait_for_incoming_call(self, timeout: float = 5.0) -> FCMIncomingCallMessage:
        """Waits asynchronously for an incoming VoIP call push notification."""
        PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        if self.received_messages:
            msg = min(self.received_messages, key=lambda m: PRIORITY_ORDER.get(m.priority.lower(), 99))
            self.received_messages.remove(msg)
            return msg

        self._new_message_event.clear()
        try:
            await asyncio.wait_for(self._new_message_event.wait(), timeout=timeout)
            msg = min(self.received_messages, key=lambda m: PRIORITY_ORDER.get(m.priority.lower(), 99))
            self.received_messages.remove(msg)
            return msg
        except asyncio.TimeoutError:
            raise TimeoutError(f"No FCM incoming call push received within {timeout}s")

    def simulate_failure(self, should_fail: bool = True) -> None:
        self.should_fail = should_fail

    def get_message_count(self) -> int:
        return len(self.received_messages)

    def clear(self) -> None:
        self.received_messages.clear()
        self._new_message_event.clear()
        self.should_fail = False
