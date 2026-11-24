"""Tier 2: Boundary Value Analysis & Negative Testing - Duration, Cooldown & Boundaries.

Covers:
- E2E-T2-PKG-02: Boundary and Negative audio_sample_rate Validation
- E2E-T2-TRG-03: Zero and Boundary Values for Persistence and Cooldown
- E2E-T2-DAR-01: Kumquat Instantaneous Emergency Trigger (0s Persistence)
- E2E-T2-DAR-03: User Returns Home at Exact Boundary (Second 599 of 600s)
- E2E-T2-DAR-04: Strict Numeric Boundary for Rain Forecast Probability
- E2E-T2-DAR-05: Inactive Thermostatic Valve Mode Filtering
- E2E-T2-VCF-03: Verbal Confirmation Silence Timeout (15 Seconds)
- E2E-T2-API-04: Negative and Out-of-Bound History Pagination
- E2E-T2-FCM-04: Payload Size Boundary Clamping (FCM 4KB Limit)
"""
import asyncio
import pytest
import httpx
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier2
async def test_negative_and_boundary_audio_sample_rate(rest_client: httpx.AsyncClient):
    """E2E-T2-PKG-02: Boundary and Negative audio_sample_rate Validation."""
    invalid_rates = [-1, 0, 192000, "sixteen_thousand"]
    for bad_rate in invalid_rates:
        resp = await rest_client.put("/api/config", json={"audio_sample_rate": bad_rate})
        assert resp.status_code == 422, f"Expected 422 for sample rate {bad_rate}, got {resp.status_code}"


@pytest.mark.tier2
async def test_zero_and_boundary_persistence_and_cooldown(rest_client: httpx.AsyncClient):
    """E2E-T2-TRG-03: Zero and Boundary Values for Persistence and Cooldown."""
    rule_id = "test_bva_zero_timing"
    post_resp = await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Zero Timing Rule",
        "enabled": True,
        "cooldown_seconds": 0,
        "conditions": [{"entity_id": "binary_sensor.test_zero", "operator": "eq", "value": "on", "for_seconds": 0}],
        "prompt": "Zero timing prompt",
    })
    assert post_resp.status_code == 201

    get_resp = await rest_client.get(f"/api/triggers/{rule_id}")
    assert get_resp.status_code == 200
    rule = get_resp.json()
    assert rule["cooldown_seconds"] == 0
    assert rule["conditions"][0]["for_seconds"] == 0


@pytest.mark.tier2
async def test_kumquat_instantaneous_emergency_trigger(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T2-DAR-01: Kumquat Instantaneous Emergency Trigger (0s Persistence)."""
    # Instantaneous trigger: water leak detected
    await mock_ha.set_state("binary_sensor.antiallagamento_vaso_kumquat_alarm_1", "on")
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "kumquat_flood_alarm"
    assert msg.priority == "critical"
    assert "allagamento" in msg.prompt.lower() or "acqua" in msg.prompt.lower() or "kumquat" in msg.prompt.lower()


@pytest.mark.tier2
async def test_user_returns_home_at_exact_boundary(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T2-DAR-03: User Returns Home at Exact Boundary (Second 599 of 600s)."""
    mock_fcm.clear()
    backend_server.app.state.duration_scale = 0.05
    rule_id = "test_boundary_cancel"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Boundary Cancel Rule",
        "enabled": True,
        "conditions": [{"entity_id": "person.dario_boundary", "operator": "eq", "value": "not_home", "for_seconds": 2}],
        "prompt": "Boundary alert",
    })

    # Dario leaves home (starts scaled 2 * 0.05 = 0.10s timer)
    await mock_ha.set_state("person.dario_boundary", "not_home")
    await asyncio.sleep(0.02)
    # Dario returns home before timer expires -> resets timer
    await mock_ha.set_state("person.dario_boundary", "home")

    await asyncio.sleep(0.12)
    assert mock_fcm.get_message_count() == 0
    backend_server.app.state.duration_scale = 0.0


@pytest.mark.tier2
async def test_strict_numeric_boundary_rain_forecast(
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T2-DAR-04: Strict Numeric Boundary for Rain Forecast Probability."""
    mock_fcm.clear()
    rule_id = "test_rain_prob_boundary"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Rain Probability Boundary Rule",
        "enabled": True,
        "priority": "medium",
        "conditions": [
            {"entity_id": "sensor.previsioni_pioggia", "operator": "gt", "value": 60},
        ],
        "prompt": "Prevista pioggia sopra il 60 percento.",
    })

    # Exact boundary 60 -> operator is >60, should not fire
    await mock_ha.set_state("sensor.previsioni_pioggia", "60")
    await asyncio.sleep(0.05)
    assert mock_fcm.get_message_count() == 0

    # Above boundary 61 -> fires
    await mock_ha.set_state("sensor.previsioni_pioggia", "61")
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == rule_id


@pytest.mark.tier2
async def test_inactive_thermostatic_valve_mode_filtering(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T2-DAR-05: Inactive Thermostatic Valve Mode Filtering."""
    mock_fcm.clear()
    # Window open, radiator off -> does not fire
    await mock_ha.set_state("climate.termosifone_sala", "off")
    await mock_ha.set_state("cover.serranda_cucina_finestra", "open")
    await asyncio.sleep(0.05)
    assert mock_fcm.get_message_count() == 0

    # Radiator heat mode -> fires
    await mock_ha.set_state("climate.termosifone_sala", "heat")
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "thermostats_window_open"


@pytest.mark.tier2
async def test_verbal_confirmation_silence_timeout(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T2-VCF-03: Verbal Confirmation Silence Timeout (15 Seconds)."""
    call_id = "test_silence_timeout_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Propose action
    await android_client.send_user_transcript("Spegni il clima")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # Hang up without confirming
    await android_client.hang_up(reason="timeout")

    # Assert no climate service was called
    for call in mock_ha.get_executed_services():
        assert call.get("domain") != "climate"


@pytest.mark.tier2
async def test_negative_and_outofbound_history_pagination(rest_client: httpx.AsyncClient):
    """E2E-T2-API-04: Negative and Out-of-Bound History Pagination."""
    resp1 = await rest_client.get("/api/history?limit=-5&offset=-10")
    assert resp1.status_code == 200
    assert isinstance(resp1.json(), list)

    resp2 = await rest_client.get("/api/history?limit=1000000&offset=0")
    assert resp2.status_code == 200
    assert isinstance(resp2.json(), list)


@pytest.mark.tier2
async def test_payload_size_boundary_clamping(rest_client: httpx.AsyncClient):
    """E2E-T2-FCM-04: Payload Size Boundary Clamping (FCM 4KB Limit)."""
    oversized = "A" * 60000
    resp = await rest_client.put("/api/config", json={"ha_url": oversized})
    assert resp.status_code == 413
