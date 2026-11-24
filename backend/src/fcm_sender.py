"""Firebase Cloud Messaging (FCM) high-priority VoIP push notification dispatcher."""

import asyncio
from abc import ABC, abstractmethod
from datetime import datetime, timezone
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional, Set, Union

from src.models import Priority

logger = logging.getLogger(__name__)


class FCMSenderBase(ABC):
    """Abstract interface for FCM push notification dispatch."""

    @abstractmethod
    def register_token(self, token: str, device_name: Optional[str] = None) -> bool:
        """Registers a client FCM device token."""
        pass

    @abstractmethod
    def unregister_token(self, token: str) -> bool:
        """Unregisters an active FCM device token."""
        pass

    @abstractmethod
    def get_registered_tokens(self) -> List[str]:
        """Returns list of registered device tokens."""
        pass

    @abstractmethod
    async def send_incoming_call_push(
        self,
        call_id: str,
        rule_id: str,
        title: str,
        prompt: str,
        priority: Union[Priority, str] = Priority.HIGH,
        token: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dispatches high-priority VoIP incoming call push."""
        pass


class FCMRecord(dict):
    """Dictionary representing captured push, supporting both direct payload keys, targets, and last['payload']."""

    def __init__(self, record_dict: Dict[str, Any]):
        super().__init__(record_dict.get("payload", {}))
        self._record = record_dict

    def __getitem__(self, key: str) -> Any:
        if key == "payload":
            return self
        if super().__contains__(key):
            return super().__getitem__(key)
        if hasattr(self, "_record") and key in self._record:
            return self._record[key]
        return super().__getitem__(key)

    def __contains__(self, key: Any) -> bool:
        if key == "payload":
            return True
        return super().__contains__(key) or (hasattr(self, "_record") and key in self._record)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default


class MockFCMSender(FCMSenderBase):
    """In-memory mock FCM dispatcher for deterministic testing and offline mode."""

    def __init__(self):
        self.tokens: Set[str] = set()
        self.sent_pushes: List[Dict[str, Any]] = []
        self.retry_count: int = 0
        self.simulate_outage_count: int = 0
        self.retry_history: List[Dict[str, Any]] = []

    def register_token(self, token: str, device_name: Optional[str] = None) -> bool:
        if not token or not token.strip():
            return False
        self.tokens.add(token.strip())
        return True

    def unregister_token(self, token: str) -> bool:
        if token in self.tokens:
            self.tokens.remove(token)
            return True
        return False

    def get_registered_tokens(self) -> List[str]:
        return sorted(list(self.tokens))

    def clear(self) -> None:
        self.tokens.clear()
        self.sent_pushes.clear()
        self.retry_count = 0
        self.simulate_outage_count = 0
        self.retry_history.clear()

    @property
    def last_push(self) -> Optional[Dict[str, Any]]:
        if not self.sent_pushes:
            return None
        rec = self.sent_pushes[-1]
        return FCMRecord(rec)

    async def send_incoming_call_push(
        self,
        call_id: str,
        rule_id: str,
        title: str,
        prompt: str,
        priority: Union[Priority, str] = Priority.HIGH,
        token: Optional[str] = None,
    ) -> Dict[str, Any]:
        p_val = priority.value if isinstance(priority, Priority) else str(priority)
        targets = [token] if token else list(self.tokens)

        # Outage retry loop with backoff
        attempts = 0
        max_attempts = 5
        while self.simulate_outage_count > 0 and attempts < max_attempts:
            self.simulate_outage_count -= 1
            self.retry_count += 1
            attempts += 1
            backoff_delay = 0.01 * (2 ** (attempts - 1))
            self.retry_history.append({
                "attempt": attempts,
                "error": "503 Service Unavailable: FCM server overload",
                "backoff_delay": backoff_delay,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
            await asyncio.sleep(backoff_delay)

        # High-priority VoIP push payload (strictly string values for FCM data block)
        payload = {
            "type": "incoming_call",
            "call_id": str(call_id),
            "rule_id": str(rule_id),
            "title": str(title),
            "prompt": str(prompt),
            "priority": p_val,
            "timestamp": str(int(time.time() * 1000)),
        }

        record = {
            "payload": payload,
            "targets": targets,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "delivered",
            "retry_attempts": attempts,
        }
        self.sent_pushes.append(record)

        return {
            "success": True,
            "sent_count": len(targets),
            "failed_count": 0,
            "mock": True,
            "call_id": call_id,
            "retries": attempts,
        }


class FCMSender(FCMSenderBase):
    """Production FCM push dispatcher using Firebase Admin SDK."""

    def __init__(
        self,
        credentials_path_or_json: Optional[str] = None,
        server_key: Optional[str] = None,
    ):
        self.tokens: Set[str] = set()
        self._initialized = False

        if credentials_path_or_json:
            try:
                import firebase_admin
                from firebase_admin import credentials

                if not firebase_admin._apps:
                    if os.path.exists(credentials_path_or_json):
                        cred = credentials.Certificate(credentials_path_or_json)
                    else:
                        cred_dict = json.loads(credentials_path_or_json)
                        cred = credentials.Certificate(cred_dict)
                    firebase_admin.initialize_app(cred)
                self._initialized = True
            except Exception as e:
                logger.error(f"Failed to initialize Firebase Admin SDK: {e}")

    def register_token(self, token: str, device_name: Optional[str] = None) -> bool:
        if token and token.strip():
            self.tokens.add(token.strip())
            return True
        return False

    def unregister_token(self, token: str) -> bool:
        if token in self.tokens:
            self.tokens.remove(token)
            return True
        return False

    def get_registered_tokens(self) -> List[str]:
        return sorted(list(self.tokens))

    async def send_incoming_call_push(
        self,
        call_id: str,
        rule_id: str,
        title: str,
        prompt: str,
        priority: Union[Priority, str] = Priority.HIGH,
        token: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self._initialized:
            logger.warning("Firebase Admin not initialized; unable to send real push")
            return {"success": False, "error": "Firebase Admin not initialized"}

        try:
            from firebase_admin import messaging
        except ImportError:
            return {"success": False, "error": "firebase_admin not installed"}

        p_val = priority.value if isinstance(priority, Priority) else str(priority)
        targets = [token] if token else list(self.tokens)

        data_payload = {
            "type": "incoming_call",
            "call_id": str(call_id),
            "rule_id": str(rule_id),
            "title": str(title),
            "prompt": str(prompt),
            "priority": p_val,
            "timestamp": str(int(time.time() * 1000)),
        }

        android_config = messaging.AndroidConfig(
            priority="high",
            ttl=60,
        )

        sent_count = 0
        failed_count = 0
        for t in targets:
            try:
                message = messaging.Message(
                    data=data_payload,
                    android=android_config,
                    token=t,
                )
                messaging.send(message)
                sent_count += 1
            except messaging.UnregisteredError:
                logger.info(f"FCM token expired; unregistering {t}")
                self.tokens.discard(t)
                failed_count += 1
            except Exception as e:
                logger.error(f"Error sending FCM message to {t}: {e}")
                failed_count += 1

        return {
            "success": sent_count > 0,
            "sent_count": sent_count,
            "failed_count": failed_count,
            "call_id": call_id,
        }
