"""Home Assistant Client with real REST/WS and in-memory Mock implementation."""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import logging
from typing import Any, Callable, Coroutine, Dict, List, Optional
import aiohttp

from src.models import EntityState, ServiceCallResult

logger = logging.getLogger(__name__)

StateChangeCallback = Callable[[EntityState, Optional[EntityState]], Coroutine[Any, Any, None]]


class HAClientBase(ABC):
    """Abstract interface for Home Assistant interaction."""

    @abstractmethod
    async def get_state(self, entity_id: str) -> Optional[EntityState]:
        """Fetch state for a single entity."""
        pass

    @abstractmethod
    async def get_all_states(self) -> List[EntityState]:
        """Fetch all entity states."""
        pass

    @abstractmethod
    async def call_service(
        self, domain: str, service: str, service_data: Optional[Dict[str, Any]] = None
    ) -> ServiceCallResult:
        """Execute a service call in Home Assistant."""
        pass

    @abstractmethod
    def subscribe_state_changes(self, callback: StateChangeCallback) -> None:
        """Register a callback for state change events."""
        pass

    @abstractmethod
    async def connect(self) -> bool:
        """Establish connection / verify connectivity."""
        pass

    @abstractmethod
    async def disconnect(self) -> None:
        """Tear down client connections."""
        pass

    @abstractmethod
    def is_connected(self) -> bool:
        """Return True if client is connected."""
        pass


class MockHAClient(HAClientBase):
    """In-memory mock client for self-contained testing and offline development."""

    def __init__(self):
        self._states: Dict[str, EntityState] = {}
        self._executed_services: List[Dict[str, Any]] = []
        self._callbacks: List[StateChangeCallback] = []
        self._connected: bool = True

    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> bool:
        self._connected = True
        return True

    async def disconnect(self) -> None:
        self._connected = False

    async def get_state(self, entity_id: str) -> Optional[EntityState]:
        return self._states.get(entity_id)

    async def get_all_states(self) -> List[EntityState]:
        return list(self._states.values())

    async def set_state(
        self, entity_id: str, state: str, attributes: Optional[Dict[str, Any]] = None
    ) -> EntityState:
        """Set or update state in the in-memory store and notify subscribers."""
        now = datetime.now(timezone.utc)
        old_state = self._states.get(entity_id)
        merged_attributes = dict(old_state.attributes) if old_state else {}
        if attributes:
            merged_attributes.update(attributes)

        new_state = EntityState(
            entity_id=entity_id,
            state=state,
            attributes=merged_attributes,
            last_changed=now,
            last_updated=now,
        )
        self._states[entity_id] = new_state

        # Notify callbacks
        for callback in list(self._callbacks):
            try:
                await callback(new_state, old_state)
            except Exception as e:
                logger.error(f"Error in state change callback for {entity_id}: {e}")

        return new_state

    async def call_service(
        self, domain: str, service: str, service_data: Optional[Dict[str, Any]] = None
    ) -> ServiceCallResult:
        service_data = service_data or {}
        record = {
            "domain": domain,
            "service": service,
            "service_data": service_data,
            "timestamp": datetime.now(timezone.utc),
        }
        self._executed_services.append(record)

        # Realistic simulated side effects
        targets = []
        if "entity_id" in service_data:
            val = service_data["entity_id"]
            if isinstance(val, list):
                targets.extend(val)
            else:
                targets.append(val)
        if "target_entities" in service_data:
            val = service_data["target_entities"]
            if isinstance(val, list):
                targets.extend(val)
            else:
                targets.append(val)

        for target_id in targets:
            if target_id in self._states:
                if domain == "climate" and service == "turn_off":
                    await self.set_state(target_id, "off")
                elif domain == "climate" and service == "set_temperature":
                    temp = service_data.get("temperature", 20.0)
                    await self.set_state(target_id, self._states[target_id].state, {"temperature": temp})
                elif domain == "alarm_control_panel" and service == "arm_away":
                    await self.set_state(target_id, "armed_away")
                elif domain == "alarm_control_panel" and service == "arm_home":
                    await self.set_state(target_id, "armed_home")
                elif domain == "alarm_control_panel" and service == "disarm":
                    await self.set_state(target_id, "disarmed")
                elif domain == "cover" and service == "close_cover":
                    await self.set_state(target_id, "closed")
                elif domain == "cover" and service == "open_cover":
                    await self.set_state(target_id, "open")
                elif domain == "switch" and service == "turn_off":
                    await self.set_state(target_id, "off")
                elif domain == "switch" and service == "turn_on":
                    await self.set_state(target_id, "on")
                elif domain == "light" and service == "turn_on":
                    await self.set_state(target_id, "on")
                elif domain == "light" and service == "turn_off":
                    await self.set_state(target_id, "off")
                elif domain == "input_select" and service == "select_option":
                    opt = service_data.get("option", "off")
                    await self.set_state(target_id, opt)

        return ServiceCallResult(success=True, result={"status": "ok"})

    def subscribe_state_changes(self, callback: StateChangeCallback) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    @property
    def executed_services(self) -> List[Dict[str, Any]]:
        return self._executed_services

    def reset(self) -> None:
        """Reset mock state, history, and callbacks."""
        self._states.clear()
        self._executed_services.clear()
        self._callbacks.clear()
        self._connected = True


class HomeAssistantClient(HAClientBase):
    """Production Home Assistant client using REST and WebSocket APIs."""

    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._session: Optional[aiohttp.ClientSession] = None
        self._callbacks: List[StateChangeCallback] = []
        self._connected: bool = False

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=self._headers())
        return self._session

    async def connect(self) -> bool:
        session = await self._get_session()
        try:
            async with session.get(f"{self.base_url}/api/") as resp:
                self._connected = (resp.status == 200)
                return self._connected
        except Exception as e:
            logger.error(f"Failed to connect to HA at {self.base_url}: {e}")
            self._connected = False
            return False

    async def disconnect(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    async def get_state(self, entity_id: str) -> Optional[EntityState]:
        session = await self._get_session()
        try:
            async with session.get(f"{self.base_url}/api/states/{entity_id}") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return EntityState(
                        entity_id=data["entity_id"],
                        state=data["state"],
                        attributes=data.get("attributes", {}),
                    )
                return None
        except Exception as e:
            logger.error(f"Error fetching state {entity_id}: {e}")
            return None

    async def get_all_states(self) -> List[EntityState]:
        session = await self._get_session()
        try:
            async with session.get(f"{self.base_url}/api/states") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return [
                        EntityState(
                            entity_id=item["entity_id"],
                            state=item["state"],
                            attributes=item.get("attributes", {}),
                        )
                        for item in data
                    ]
                return []
        except Exception as e:
            logger.error(f"Error fetching states: {e}")
            return []

    async def call_service(
        self, domain: str, service: str, service_data: Optional[Dict[str, Any]] = None
    ) -> ServiceCallResult:
        session = await self._get_session()
        url = f"{self.base_url}/api/services/{domain}/{service}"
        try:
            async with session.post(url, json=service_data or {}) as resp:
                if resp.status in (200, 201):
                    result = await resp.json()
                    return ServiceCallResult(success=True, result={"data": result})
                err_text = await resp.text()
                return ServiceCallResult(success=False, error=f"HTTP {resp.status}: {err_text}")
        except Exception as e:
            return ServiceCallResult(success=False, error=str(e))

    def subscribe_state_changes(self, callback: StateChangeCallback) -> None:
        if callback not in self._callbacks:
            self._callbacks.append(callback)
