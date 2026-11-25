"""Home Assistant WebSocket client: auth, state cache, service calls, auto-reconnect."""
import asyncio
import logging

import aiohttp

log = logging.getLogger(__name__)

MAX_BACKOFF = 30.0
COMMAND_TIMEOUT = 15.0
CONNECT_TIMEOUT = 15.0


class HAError(Exception):
    pass


class HAAuthError(HAError):
    pass


class HAClient:
    def __init__(self, url: str, token: str, backoff_base: float = 1.0,
                 command_timeout: float = COMMAND_TIMEOUT, connect_timeout: float = CONNECT_TIMEOUT):
        self._url, self._token, self._base = url, token, backoff_base
        self._cmd_timeout, self._conn_timeout = command_timeout, connect_timeout
        self._session: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task | None = None
        self._states: dict[str, dict] = {}
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self.connected = False
        self._reader: asyncio.Task | None = None

    async def start(self) -> None:
        self._session = aiohttp.ClientSession()
        try:
            await self._connect()  # HAAuthError propagates, no retry
        except HAAuthError:
            await self.stop()
            raise
        except (aiohttp.ClientError, OSError, TimeoutError, HAError) as e:
            log.warning("HA initial connect failed: %s", e)
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        self._mark_disconnected()
        if self._ws:
            await self._ws.close()
            self._ws = None
        if self._session:
            await self._session.close()
            self._session = None

    def get_state(self, entity_id: str) -> dict | None:
        return self._states.get(entity_id)

    def all_states(self) -> list[dict]:
        return list(self._states.values())

    async def exposed_entities(self) -> set[str] | None:
        """Entities exposed to Assist (Settings > Voice assistants > Expose); None if unreadable."""
        try:
            result = await self._command({"type": "homeassistant/expose_entity/list"})
        except HAError as e:
            log.warning("cannot read Assist exposed entities: %s", e)
            return None
        return {eid for eid, a in (result or {}).get("exposed_entities", {}).items() if a.get("conversation")}

    async def call_service(self, domain: str, service: str, data: dict) -> None:
        await self._command({"type": "call_service", "domain": domain,
                             "service": service, "service_data": data})

    async def fire_event(self, event_type: str, data: dict) -> None:
        await self._command({"type": "fire_event", "event_type": event_type, "event_data": data})

    async def _command(self, msg: dict):
        if not self.connected or self._ws is None:
            raise HAError("not_connected")
        self._next_id += 1
        mid = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        try:
            try:
                await self._ws.send_json({"id": mid, **msg})
            except (ConnectionResetError, aiohttp.ClientError):
                raise HAError("not_connected")
            try:
                return await asyncio.wait_for(fut, self._cmd_timeout)
            except asyncio.TimeoutError:
                raise HAError("timeout")
        finally:
            self._pending.pop(mid, None)

    def _mark_disconnected(self):
        self.connected = False
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(HAError("not_connected"))

    async def _connect(self) -> None:
        self._next_id = 0  # ids are per connection
        if self._ws:
            await self._ws.close()
            self._ws = None
        try:
            async with asyncio.timeout(self._conn_timeout):
                self._ws = await self._session.ws_connect(self._url, heartbeat=30)
                await self._ws.receive_json()  # auth_required
                await self._ws.send_json({"type": "auth", "access_token": self._token})
                reply = await self._ws.receive_json()
                if reply.get("type") != "auth_ok":
                    raise HAAuthError(reply.get("message", "auth failed"))
                # Reader must run to resolve the commands below.
                self._states = {}
                self._reader = asyncio.create_task(self._read(self._ws))
                self.connected = True
                # Subscribe first so no change is lost between get_states and subscribe.
                await self._command({"type": "subscribe_events", "event_type": "state_changed"})
                states = await self._command({"type": "get_states"})
                # events that arrived while get_states was in flight are newer than the snapshot
                self._states = {**{s["entity_id"]: s for s in states}, **self._states}
        except BaseException:
            if self._reader:
                self._reader.cancel()
            self._mark_disconnected()
            if self._ws:
                await self._ws.close()
                self._ws = None
            raise

    async def _read(self, ws) -> None:
        try:
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    break
                m = msg.json()
                if m.get("type") == "result":
                    fut = self._pending.get(m.get("id"))
                    if fut and not fut.done():
                        if m.get("success"):
                            fut.set_result(m.get("result"))
                        else:
                            fut.set_exception(HAError((m.get("error") or {}).get("message", "error")))
                elif m.get("type") == "event":
                    d = (m.get("event") or {}).get("data") or {}
                    eid = d.get("entity_id")
                    if eid and d.get("new_state"):
                        self._states[eid] = d["new_state"]
                    elif eid:
                        self._states.pop(eid, None)
        except Exception:
            log.exception("HA reader failed, reconnecting")
        finally:
            self._mark_disconnected()
            await ws.close()

    async def _run(self) -> None:
        delay = self._base
        while True:
            if self.connected:
                await asyncio.gather(self._reader, return_exceptions=True)
                delay = self._base
            else:
                await asyncio.sleep(delay)
                try:
                    await self._connect()
                    continue
                except HAAuthError:
                    log.error("HA auth rejected, giving up")
                    return
                except (aiohttp.ClientError, OSError, TimeoutError, HAError) as e:
                    log.warning("HA reconnect failed: %s", e)
                    delay = min(delay * 2, MAX_BACKOFF)
                    continue
