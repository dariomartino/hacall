"""Home Assistant WebSocket client: auth, state cache, service calls, auto-reconnect."""
import asyncio
import logging
from collections.abc import Awaitable, Callable

import aiohttp

log = logging.getLogger(__name__)

MAX_BACKOFF = 30.0
COMMAND_TIMEOUT = 15.0
CONNECT_TIMEOUT = 15.0
MAX_MSG = 64 * 1024 * 1024  # registry list replies on big installs exceed aiohttp's 4 MB default
# "Freddo" = the house uses the ACs (even to heat): radiators are out of use though their state stays "heat"
RADIATORS_OFF = ("input_select.stato_clima", "Freddo")


def climate_kind(state: dict) -> str:
    """An air conditioner can cool, a radiator cannot."""
    modes = (state.get("attributes") or {}).get("hvac_modes") or []
    return "climatizzatore" if "cool" in modes or "heat_cool" in modes else "termosifone"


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
        self.ready = False  # connected and the state cache fully loaded
        self._reader: asyncio.Task | None = None
        self._event_listeners: list[tuple[str, Callable[[dict, str | None], Awaitable[None]]]] = []
        self._state_listeners: list[Callable[[str], None]] = []
        self._connect_listeners: list[Callable[[], None]] = []
        self._bg: set[asyncio.Task] = set()
        self._subscribed: set[str] = set()  # event types subscribed on the current connection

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

    def add_event_listener(self, event_type: str, cb: Callable[[dict, str | None], Awaitable[None]]) -> None:
        """cb(event_data, context_id); subscribed on every (re)connect."""
        self._event_listeners.append((event_type, cb))
        if self.connected:
            self._spawn(self._subscribe(event_type))

    async def _subscribe(self, event_type: str) -> None:
        if event_type in self._subscribed:
            return
        self._subscribed.add(event_type)
        try:
            await self._command({"type": "subscribe_events", "event_type": event_type})
        except HAError:
            self._subscribed.discard(event_type)  # not connected: _connect resubscribes
            raise

    def add_state_listener(self, cb: Callable[[str], None]) -> None:
        self._state_listeners.append(cb)

    def add_connect_listener(self, cb: Callable[[], None]) -> None:
        """cb() after every successful (re)connect, once the states are loaded."""
        self._connect_listeners.append(cb)

    def automation_for_context(self, context_id: str | None) -> str | None:
        """HA stamps an automation entity's state with the run's context when it triggers."""
        if not context_id:
            return None
        for eid, s in self._states.items():
            if eid.startswith("automation.") and (s.get("context") or {}).get("id") == context_id:
                return eid
        return None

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

    async def command(self, msg: dict, timeout: float | None = None):
        """Any WS command (registries, validate_config, ...)."""
        return await self._command(msg, timeout)

    def _rest_base(self) -> str:
        u = self._url.replace("wss://", "https://", 1).replace("ws://", "http://", 1)
        u = u.removesuffix("/websocket").rstrip("/")
        return u if u.endswith("/api") else u + "/api"

    async def rest(self, method: str, path: str, json: dict | None = None):
        if self._session is None:
            raise HAError("not_connected")
        try:
            async with self._session.request(
                    method, self._rest_base() + path, json=json,
                    headers={"Authorization": f"Bearer {self._token}"},
                    timeout=aiohttp.ClientTimeout(total=self._cmd_timeout)) as r:
                if r.status >= 400:
                    raise HAError(f"http {r.status}")
                return await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:  # ValueError: bad JSON body
            raise HAError(f"rest failed: {e}")

    async def _command(self, msg: dict, timeout: float | None = None):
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
                return await asyncio.wait_for(fut, timeout or self._cmd_timeout)
            except asyncio.TimeoutError:
                raise HAError("timeout")
        finally:
            self._pending.pop(mid, None)

    def _mark_disconnected(self):
        self.connected = self.ready = False
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(HAError("not_connected"))

    async def _connect(self) -> None:
        self._next_id = 0  # ids are per connection
        self.ready = False
        if self._ws:
            await self._ws.close()
            self._ws = None
        try:
            async with asyncio.timeout(self._conn_timeout):
                self._ws = await self._session.ws_connect(self._url, heartbeat=30, max_msg_size=MAX_MSG)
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
                self._subscribed = {"state_changed"}
                for et in {et for et, _ in self._event_listeners}:
                    await self._subscribe(et)
                states = await self._command({"type": "get_states"})
                # events that arrived while get_states was in flight are newer than the snapshot
                self._states = {**{s["entity_id"]: s for s in states}, **self._states}
                self.ready = True
            for ccb in self._connect_listeners:
                try:
                    ccb()
                except Exception:
                    log.exception("connect listener failed")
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
                    ev = m.get("event") or {}
                    d = ev.get("data") or {}
                    if ev.get("event_type") == "state_changed":
                        eid = d.get("entity_id")
                        if eid and d.get("new_state"):
                            self._states[eid] = d["new_state"]
                        elif eid:
                            self._states.pop(eid, None)
                        if eid:
                            for scb in self._state_listeners:
                                try:
                                    scb(eid)
                                except Exception:
                                    log.exception("state listener failed")
                    for et, cb in self._event_listeners:
                        if et == ev.get("event_type"):
                            self._spawn(cb(d, (ev.get("context") or {}).get("id")))
        except Exception:
            log.exception("HA reader failed, reconnecting")
        finally:
            self._mark_disconnected()
            await ws.close()

    def _spawn(self, coro) -> None:
        # own task: a slow or failing listener must not stall or kill the reader
        async def guard():
            try:
                await coro
            except Exception:
                log.exception("event listener failed")
        t = asyncio.create_task(guard())
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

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
