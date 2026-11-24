"""Feature 10: Backend REST APIs (T1-API) Test Cases."""
import pytest
import httpx


@pytest.mark.tier1
async def test_rest_health_check(rest_client: httpx.AsyncClient):
    """E2E-T1-API-01: Health Check Endpoint (GET /health)."""
    resp = await rest_client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "version" in data
    assert data["ha_connected"] is True
    assert "active_provider" in data


@pytest.mark.tier1
async def test_rest_triggers_list(rest_client: httpx.AsyncClient):
    """E2E-T1-API-02: Trigger Rules List (GET /api/triggers)."""
    resp = await rest_client.get("/api/triggers")
    assert resp.status_code == 200
    rules = resp.json()
    assert isinstance(rules, list)
    assert len(rules) >= 5
    for r in rules:
        assert "id" in r
        assert "name" in r
        assert "priority" in r
        assert "conditions" in r


@pytest.mark.tier1
async def test_rest_trigger_create(rest_client: httpx.AsyncClient):
    """E2E-T1-API-03: Trigger Rule Creation (POST /api/triggers)."""
    payload = {
        "id": "rule_custom_garden",
        "name": "Giardino Irrigazione Allerta",
        "enabled": True,
        "priority": "medium",
        "conditions": [{"entity_id": "sensor.umidita_terreno", "operator": "lt", "value": 30}],
        "prompt": "Il terreno del giardino è asciutto. Vuoi irrigare?",
    }
    resp = await rest_client.post("/api/triggers", json=payload)
    assert resp.status_code == 201
    created = resp.json()
    assert created["id"] == "rule_custom_garden"
    assert created["name"] == "Giardino Irrigazione Allerta"


@pytest.mark.tier1
async def test_rest_trigger_crud_lifecycle(rest_client: httpx.AsyncClient):
    """E2E-T1-API-04: Trigger Rule CRUD Operations."""
    # 1. Create
    rule_id = "rule_crud_sample"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Sample CRUD Rule",
        "enabled": True,
        "priority": "low",
        "conditions": [],
        "prompt": "Test prompt",
    })

    # 2. Read (GET)
    get_resp = await rest_client.get(f"/api/triggers/{rule_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["name"] == "Sample CRUD Rule"

    # 3. Update (PUT)
    put_resp = await rest_client.put(f"/api/triggers/{rule_id}", json={"enabled": False, "priority": "high"})
    assert put_resp.status_code == 200
    assert put_resp.json()["enabled"] is False
    assert put_resp.json()["priority"] == "high"

    # 4. Delete (DELETE)
    del_resp = await rest_client.delete(f"/api/triggers/{rule_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    # 5. Verify 404
    get_del = await rest_client.get(f"/api/triggers/{rule_id}")
    assert get_del.status_code == 404


@pytest.mark.tier1
async def test_rest_call_history_pagination(rest_client: httpx.AsyncClient):
    """E2E-T1-API-05: Call History Retrieval with Pagination (GET /api/history)."""
    resp = await rest_client.get("/api/history?limit=5&offset=0")
    assert resp.status_code == 200
    history = resp.json()
    assert isinstance(history, list)
    assert len(history) <= 5
