"""Unit tests for complete FastAPI REST API endpoints."""

import httpx
import pytest
from src.main import app
from src.models import ConditionOperator, Priority, TriggerCondition, TriggerRuleCreate


@pytest.mark.asyncio
async def test_health_endpoint(async_client: httpx.AsyncClient):
    """Test /health endpoint returns ok and status metadata."""
    async with app.router.lifespan_context(app):
        resp = await async_client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["version"] == "1.0.0"
        assert data["ha_connected"] is True
        assert data["rules_count"] == 8
        assert "active_calls" in data


@pytest.mark.asyncio
async def test_fcm_token_registration(async_client: httpx.AsyncClient):
    """Test POST /api/config/fcm-token registers FCM device token."""
    async with app.router.lifespan_context(app):
        payload = {"token": "fcm_test_token_123", "device_name": "Pixel 8 Pro"}
        resp = await async_client.post("/api/config/fcm-token", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "registered"
        assert data["token"] == "fcm_test_token_123"
        assert data["device_name"] == "Pixel 8 Pro"


@pytest.mark.asyncio
async def test_fcm_token_invalid_payload(async_client: httpx.AsyncClient):
    """Test POST /api/config/fcm-token rejects empty token with 422."""
    async with app.router.lifespan_context(app):
        resp = await async_client.post("/api/config/fcm-token", json={"token": ""})
        assert resp.status_code == 422


@pytest.mark.asyncio
async def test_triggers_crud_lifecycle(async_client: httpx.AsyncClient):
    """Test full CRUD lifecycle for trigger rules."""
    async with app.router.lifespan_context(app):
        # 1. Create trigger
        new_trigger = {
            "name": "Custom Window Sensor",
            "description": "Alert when kitchen window open",
            "priority": "high",
            "conditions": [
                {
                    "entity_id": "binary_sensor.kitchen_window",
                    "operator": "eq",
                    "value": "on",
                }
            ],
            "cooldown_seconds": 600,
        }
        create_resp = await async_client.post("/api/triggers", json=new_trigger)
        assert create_resp.status_code == 201
        created = create_resp.json()
        rule_id = created["id"]
        assert created["name"] == "Custom Window Sensor"

        # 2. Get trigger
        get_resp = await async_client.get(f"/api/triggers/{rule_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["name"] == "Custom Window Sensor"

        # 3. Update trigger
        update_payload = {"name": "Updated Window Sensor", "cooldown_seconds": 900}
        put_resp = await async_client.put(f"/api/triggers/{rule_id}", json=update_payload)
        assert put_resp.status_code == 200
        assert put_resp.json()["name"] == "Updated Window Sensor"
        assert put_resp.json()["cooldown_seconds"] == 900

        # 4. Delete trigger
        del_resp = await async_client.delete(f"/api/triggers/{rule_id}")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

        # 5. Verify 404 after deletion
        get_after_del = await async_client.get(f"/api/triggers/{rule_id}")
        assert get_after_del.status_code == 404


@pytest.mark.asyncio
async def test_test_fire_trigger_endpoint(async_client: httpx.AsyncClient):
    """Test manual test-fire trigger endpoint creates session and dispatches push."""
    async with app.router.lifespan_context(app):
        resp = await async_client.post("/api/triggers/kumquat_flood_alarm/test")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "dispatched"
        assert "call_id" in data


@pytest.mark.asyncio
async def test_actions_catalog(async_client: httpx.AsyncClient):
    """Test GET /api/actions returns catalog of actions from preconfigured triggers."""
    async with app.router.lifespan_context(app):
        resp = await async_client.get("/api/actions")
        assert resp.status_code == 200
        actions = resp.json()
        assert len(actions) > 0
        services = [a["service"] for a in actions]
        assert "climate.turn_off" in services
        assert "alarm_control_panel.arm_away" in services


@pytest.mark.asyncio
async def test_action_direct_execution(async_client: httpx.AsyncClient):
    """Test POST /api/actions/execute directly calls HA service."""
    async with app.router.lifespan_context(app):
        payload = {
            "service": "climate.turn_off",
            "service_data": {},
            "target_entity": "climate.gree_ac_sala_sala",
        }
        resp = await async_client.post("/api/actions/execute", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_call_history_endpoint(async_client: httpx.AsyncClient):
    """Test GET /api/history returns recorded calls."""
    async with app.router.lifespan_context(app):
        # Fire test call
        await async_client.post("/api/triggers/kumquat_flood_alarm/test")
        resp = await async_client.get("/api/history")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_public_config_endpoint(async_client: httpx.AsyncClient):
    """Test /api/config returns public configuration without leaking tokens."""
    async with app.router.lifespan_context(app):
        resp = await async_client.get("/api/config")
        assert resp.status_code == 200
        data = resp.json()
        assert "ha_url" in data
        assert "default_ai_provider" in data
        assert "ha_token" not in data
        assert "gemini_api_key" not in data


@pytest.mark.asyncio
async def test_config_update_endpoint(async_client: httpx.AsyncClient):
    """Test PUT /api/config updates configuration parameters."""
    async with app.router.lifespan_context(app):
        resp = await async_client.put(
            "/api/config",
            json={"default_ai_provider": "claude", "audio_sample_rate": 24000},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["default_ai_provider"] == "claude"
        assert data["audio_sample_rate"] == 24000
