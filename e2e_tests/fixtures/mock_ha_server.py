"""Mock Home Assistant state server adapter for E2E tests."""
import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Callable, Coroutine, Dict, List, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class EntityState(BaseModel):
    """Pydantic representation of Home Assistant entity state."""
    entity_id: str
    state: str
    attributes: Dict[str, Any] = Field(default_factory=dict)
    last_changed: Optional[datetime] = None
    last_updated: Optional[datetime] = None


StateChangeCallback = Callable[[EntityState, Optional[EntityState]], Coroutine[Any, Any, None]]


class MockHAServerAdapter:
    """
    Adapter providing high-level testing primitives over Mock Home Assistant.
    Can operate standalone or wrap backend MockHAClient.
    """
    def __init__(self, backend_client=None):
        self._backend_client = backend_client
        self._states: Dict[str, EntityState] = {}
        self._executed_services: List[Dict[str, Any]] = []
        self._callbacks: List[StateChangeCallback] = []
        self._connected: bool = True

    def attach_backend_client(self, client) -> None:
        """Attaches genuine backend MockHAClient singleton."""
        self._backend_client = client

    def is_connected(self) -> bool:
        if self._backend_client and hasattr(self._backend_client, "is_connected"):
            return self._backend_client.is_connected()
        return self._connected

    async def connect(self) -> bool:
        if self._backend_client and hasattr(self._backend_client, "connect"):
            return await self._backend_client.connect()
        self._connected = True
        return True

    async def disconnect(self) -> None:
        if self._backend_client and hasattr(self._backend_client, "disconnect"):
            await self._backend_client.disconnect()
        self._connected = False

    def subscribe_state_changes(self, callback: StateChangeCallback) -> None:
        if self._backend_client and hasattr(self._backend_client, "subscribe_state_changes"):
            self._backend_client.subscribe_state_changes(callback)
        else:
            self._callbacks.append(callback)

    async def set_state(
        self,
        entity_id: str,
        state: str,
        attributes: Optional[Dict[str, Any]] = None
    ) -> EntityState:
        """Sets entity state and emits state_changed notification to TriggerEngine."""
        now = datetime.now(timezone.utc)
        if self._backend_client and hasattr(self._backend_client, "set_state"):
            res = await self._backend_client.set_state(entity_id, state, attributes)
            if isinstance(res, EntityState):
                return res
            return EntityState(
                entity_id=getattr(res, "entity_id", entity_id),
                state=getattr(res, "state", state),
                attributes=getattr(res, "attributes", attributes or {}),
                last_changed=getattr(res, "last_changed", now),
                last_updated=getattr(res, "last_updated", now)
            )

        old_state = self._states.get(entity_id)
        new_state = EntityState(
            entity_id=entity_id,
            state=state,
            attributes=attributes or (old_state.attributes if old_state else {}),
            last_changed=now,
            last_updated=now
        )
        self._states[entity_id] = new_state
        for cb in self._callbacks:
            try:
                await cb(new_state, old_state)
            except Exception as e:
                logger.error(f"Error in mock state callback: {e}")
        return new_state

    async def get_state(self, entity_id: str) -> Optional[EntityState]:
        if self._backend_client and hasattr(self._backend_client, "get_state"):
            res = await self._backend_client.get_state(entity_id)
            if res is None:
                return None
            if isinstance(res, EntityState):
                return res
            return EntityState(
                entity_id=getattr(res, "entity_id", entity_id),
                state=getattr(res, "state", ""),
                attributes=getattr(res, "attributes", {})
            )
        return self._states.get(entity_id)

    async def get_all_states(self) -> List[EntityState]:
        if self._backend_client and hasattr(self._backend_client, "get_all_states"):
            res = await self._backend_client.get_all_states()
            return [
                r if isinstance(r, EntityState) else EntityState(
                    entity_id=getattr(r, "entity_id", ""),
                    state=getattr(r, "state", ""),
                    attributes=getattr(r, "attributes", {})
                )
                for r in res
            ]
        return list(self._states.values())

    async def call_service(
        self,
        domain: str,
        service: str,
        service_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Executes a Home Assistant service and applies simulated physical state changes."""
        service_data = service_data or {}
        call_record = {
            "domain": domain,
            "service": service,
            "service_data": service_data,
            "timestamp": datetime.now(timezone.utc)
        }
        if self._backend_client and hasattr(self._backend_client, "call_service"):
            res = await self._backend_client.call_service(domain, service, service_data)
            return {"success": getattr(res, "success", True), "result": getattr(res, "result", {"status": "ok"})}

        self._executed_services.append(call_record)
        # Apply simulated physical side-effects
        entity_id = service_data.get("entity_id")
        if entity_id:
            entities = entity_id if isinstance(entity_id, list) else [entity_id]
            for ent in entities:
                if domain == "climate" and service == "turn_off":
                    await self.set_state(ent, "off")
                elif domain == "alarm_control_panel" and service == "arm_away":
                    await self.set_state(ent, "armed_away")
                elif domain == "alarm_control_panel" and service == "arm_home":
                    await self.set_state(ent, "armed_home")
                elif domain == "cover" and service == "close_cover":
                    await self.set_state(ent, "closed")
                elif domain == "switch" and service == "turn_off":
                    await self.set_state(ent, "off")
                elif domain == "light" and service == "turn_on":
                    await self.set_state(ent, "on")

        return {"success": True, "result": {"status": "ok"}}

    def get_executed_services(self) -> List[Dict[str, Any]]:
        if self._backend_client and hasattr(self._backend_client, "executed_services"):
            return self._backend_client.executed_services
        return self._executed_services

    async def wait_for_service_call(
        self,
        domain: str,
        service: str,
        entity_id: Optional[str] = None,
        timeout: float = 5.0
    ) -> Dict[str, Any]:
        """Polls until a specific service call is registered or times out."""
        loop = asyncio.get_event_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            services = self.get_executed_services()
            for call in services:
                if call.get("domain") == domain and call.get("service") == service:
                    if not entity_id or call.get("service_data", {}).get("entity_id") == entity_id:
                        return call
            await asyncio.sleep(0.05)
        raise TimeoutError(f"Service {domain}.{service} (entity={entity_id}) was not called within {timeout}s")

    def assert_service_called(self, domain: str, service: str, entity_id: Optional[str] = None) -> None:
        """Asserts that a service call was intercepted."""
        services = self.get_executed_services()
        for call in services:
            if call.get("domain") == domain and call.get("service") == service:
                if not entity_id or call.get("service_data", {}).get("entity_id") == entity_id:
                    return
        raise AssertionError(
            f"Expected service call {domain}.{service} (entity={entity_id}) not found. Executed: {services}"
        )

    def reset(self) -> None:
        self._states.clear()
        self._executed_services.clear()
        # self._callbacks.clear() - preserved for TriggerEngine state change subscription
        self._connected = True
        if self._backend_client:
            if hasattr(self._backend_client, "_states"):
                self._backend_client._states.clear()
            if hasattr(self._backend_client, "_executed_services"):
                self._backend_client._executed_services.clear()
            self._backend_client._connected = True
