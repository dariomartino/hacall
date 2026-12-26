"""Fake Home Assistant WebSocket server (test-only), real HA WS protocol shapes."""
import json
import re
from datetime import datetime, timezone

from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestServer

TOKEN = "good-token"


class FakeHA:
    def __init__(self, token: str = TOKEN):
        self.token = token
        self.states: dict[str, dict] = {}
        self.service_calls: list[dict] = []
        self.events: list[dict] = []
        self.exposed: dict[str, dict] = {}
        self._fail: str | None = None
        self.services: dict[str, dict] = {}  # get_services reply
        self.response: dict | None = {"id": "r1"}  # for calls with return_response
        self.responses: dict[str, dict | str] = {}  # "domain.service" -> its response; a string is an error
        self.history: dict[str, list] = {}
        self.entity_registry: list[dict] = []
        self.devices: list[dict] = []
        self.areas: list[dict] = []
        self.labels: list[dict] = []
        self.automation_configs: dict[str, dict] = {}
        self.related: dict[str, dict] = {}  # entity_id -> search/related reply
        self.related_calls: list[str] = []
        self.validate_error: str | None = None
        self.new_entity_labels: list[str] = []
        self.hang_next: str | None = None
        self.fail_type: str | None = None  # WS command type answered with an error, once
        self.rest_override: tuple[int, str] | None = None  # (status, body) for automation config REST, once
        self._conns: list[web.WebSocketResponse] = []
        self._subs: list[tuple[web.WebSocketResponse, int, str]] = []
        app = web.Application()
        app.router.add_get("/api/websocket", self._ws)
        app.router.add_route("*", "/api/config/automation/config/{id}", self._rest_automation)
        self._server = TestServer(app)

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self._server.port}/api/websocket"

    async def start(self):
        await self._server.start_server()

    async def stop(self):
        await self.drop_connections()
        await self._server.close()

    async def drop_connections(self):
        for ws in list(self._conns):
            await ws.close()
        self._conns.clear()
        self._subs.clear()

    async def send_raw(self, text: str):
        for ws in list(self._conns):
            await ws.send_str(text)

    def fail_next_service(self, message: str):
        self._fail = message

    def _make_state(self, entity_id, state, attributes):
        now = datetime.now(timezone.utc).isoformat()
        return {"entity_id": entity_id, "state": state, "attributes": attributes or {},
                "last_changed": now, "last_updated": now}

    def add_state(self, entity_id, state, attributes=None):
        """Seed a state without pushing an event."""
        self.states[entity_id] = self._make_state(entity_id, state, attributes)

    async def set_state(self, entity_id, state, attributes=None):
        old = self.states.get(entity_id)
        new = self.states[entity_id] = self._make_state(entity_id, state, attributes)
        await self._push("state_changed", {"entity_id": entity_id, "old_state": old, "new_state": new})

    async def fire(self, event_type, data, context_id=None):
        await self._push(event_type, data, context_id)

    async def _push(self, event_type, data, context_id=None):
        self._subs = [s for s in self._subs if not s[0].closed]
        for ws, mid, et in self._subs:
            if et == event_type:
                await ws.send_json({"id": mid, "type": "event", "event": {
                    "event_type": event_type, "data": data, "context": {"id": context_id}}})

    async def _rest_automation(self, request):
        if request.headers.get("Authorization") != f"Bearer {self.token}":
            return web.Response(status=401)
        aid = request.match_info["id"]
        if self.rest_override:
            (status, body), self.rest_override = self.rest_override, None
            return web.Response(status=status, text=body)
        if request.method == "GET":
            if aid not in self.automation_configs:
                return web.Response(status=404)
            return web.json_response(self.automation_configs[aid])
        if request.method == "POST":
            cfg = await request.json()
            self.automation_configs[aid] = cfg
            eid = "automation." + re.sub(r"\W+", "_", cfg.get("alias", aid).lower()).strip("_")
            if not any(e["unique_id"] == aid for e in self.entity_registry):
                self.entity_registry.append({"entity_id": eid, "unique_id": aid, "platform": "automation",
                                             "device_id": None, "area_id": None,
                                             "labels": list(self.new_entity_labels)})
            await self.set_state(eid, "on", {"friendly_name": cfg.get("alias", aid), "id": aid})
            return web.json_response({"result": "ok"})
        if request.method == "DELETE":
            if self.automation_configs.pop(aid, None) is None:
                return web.Response(status=404)
            for e in [e for e in self.entity_registry if e["unique_id"] == aid]:
                self.entity_registry.remove(e)
                self.states.pop(e["entity_id"], None)
            return web.json_response({"result": "ok"})
        return web.Response(status=405)

    async def _ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._conns.append(ws)
        await ws.send_json({"type": "auth_required", "ha_version": "2025.1.0"})
        msg = await ws.receive()
        if msg.type != WSMsgType.TEXT:
            return ws
        if json.loads(msg.data).get("access_token") != self.token:
            await ws.send_json({"type": "auth_invalid", "message": "Invalid access token"})
            await ws.close()
            return ws
        await ws.send_json({"type": "auth_ok", "ha_version": "2025.1.0"})
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                break
            await self._handle(ws, json.loads(msg.data))
        return ws

    async def _handle(self, ws, m):
        mid, t = m["id"], m["type"]
        if self.hang_next == t:
            self.hang_next = None
            return
        if self.fail_type == t:
            self.fail_type = None
            await ws.send_json({"id": mid, "type": "result", "success": False,
                                "error": {"code": "unknown_error", "message": "boom"}})
            return
        ok = {"id": mid, "type": "result", "success": True, "result": None}
        if t == "get_states":
            ok["result"] = list(self.states.values())
        elif t == "subscribe_events":
            self._subs.append((ws, mid, m.get("event_type")))
        elif t == "call_service":
            if self._fail:
                msg, self._fail = self._fail, None
                ok = {"id": mid, "type": "result", "success": False,
                      "error": {"code": "home_assistant_error", "message": msg}}
            else:
                self.service_calls.append({"domain": m["domain"], "service": m["service"],
                                           "service_data": m.get("service_data", {})})
                if m.get("return_response"):
                    answer = self.responses.get(f"{m['domain']}.{m['service']}", self.response)
                    if isinstance(answer, str):
                        ok = {"id": mid, "type": "result", "success": False,
                              "error": {"code": "home_assistant_error", "message": answer}}
                    else:
                        ok["result"] = {"context": {}, "response": answer}
        elif t == "get_services":
            ok["result"] = self.services
        elif t == "homeassistant/expose_entity/list":
            ok["result"] = {"exposed_entities": self.exposed}
        elif t == "config/entity_registry/list":
            ok["result"] = self.entity_registry
        elif t == "config/entity_registry/get":
            ok["result"] = next((e for e in self.entity_registry if e["entity_id"] == m["entity_id"]), None)
        elif t == "history/history_during_period":
            ok["result"] = {e: self.history[e] for e in m["entity_ids"] if e in self.history}
        elif t == "config/entity_registry/update":
            for e in self.entity_registry:
                if e["entity_id"] == m["entity_id"]:
                    e["labels"] = m["labels"]
        elif t == "config/device_registry/list":
            ok["result"] = self.devices
        elif t == "config/area_registry/list":
            ok["result"] = self.areas
        elif t == "config/label_registry/list":
            ok["result"] = self.labels
        elif t == "config/label_registry/create":
            lab = {"label_id": re.sub(r"\W+", "_", m["name"].lower()), "name": m["name"]}
            self.labels.append(lab)
            ok["result"] = lab
        elif t == "validate_config":
            bad = {"valid": False, "error": self.validate_error}
            good = {"valid": True, "error": None}
            ok["result"] = {"triggers": bad if self.validate_error else good, "conditions": good}
        elif t == "search/related":
            self.related_calls.append(m["item_id"])
            ok["result"] = self.related.get(m["item_id"], {})
        elif t == "fire_event":
            self.events.append({"event_type": m["event_type"], "event_data": m.get("event_data", {})})
        await ws.send_json(ok)
