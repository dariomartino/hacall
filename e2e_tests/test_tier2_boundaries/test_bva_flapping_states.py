"""Tier 2: Boundary Value Analysis & Negative Testing - Flapping States & Ambiguities.

Covers:
- E2E-T2-TRG-01: Rapid Flapping Within Duration Window (for_seconds)
- E2E-T2-TRG-05: Entity State Update with Missing / None Attributes
- E2E-T2-DAR-02: Partial Entity Unavailability in 16-Cover Array
- E2E-T2-HAC-05: High-Frequency Event Burst Concurrency (100 Events / 100ms)
- E2E-T2-VCF-01: Ambiguous Verbal Response Classification (CLARIFY State)
- E2E-T2-VCF-04: Contradictory In-Utterance Confirmation Phrases
- E2E-T2-VCF-05: Unrelated Command Spoken During Pending Confirmation
- E2E-T2-E2E-03: User Reverses Confirmation Decision Mid-Utterance
- E2E-T2-API-05: Concurrency Conflict on Simultaneous Trigger Updates
"""
import asyncio
import pytest
import httpx

from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import EntityState, MockHAServerAdapter


@pytest.mark.tier2
async def test_rapid_flapping_within_duration_window(
    backend_server: E2EBackendServer,
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T2-TRG-01: Rapid Flapping Within Duration Window (for_seconds)."""
    mock_fcm.clear()
    backend_server.app.state.duration_scale = 0.05
    rule_id = "test_flapping_rule"
    await rest_client.post("/api/triggers", json={
        "id": rule_id,
        "name": "Flapping Test Rule",
        "enabled": True,
        "conditions": [{"entity_id": "binary_sensor.flap_sensor", "operator": "eq", "value": "on", "for_seconds": 2}],
        "prompt": "Flapping alert",
    })

    # Turn on (starts 2 * 0.05 = 0.10s timer)
    await mock_ha.set_state("binary_sensor.flap_sensor", "on")
    await asyncio.sleep(0.03)

    # Turn off (cancels timer)
    await mock_ha.set_state("binary_sensor.flap_sensor", "off")
    await asyncio.sleep(0.02)

    # Turn on again (restarts fresh 0.10s timer)
    await mock_ha.set_state("binary_sensor.flap_sensor", "on")
    await asyncio.sleep(0.05)
    # At t=0.05s from second start, timer hasn't fired yet
    assert mock_fcm.get_message_count() == 0

    # Wait for remaining duration
    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == rule_id
    backend_server.app.state.duration_scale = 0.0


@pytest.mark.tier2
async def test_entity_state_missing_or_none_attributes(mock_ha: MockHAServerAdapter):
    """E2E-T2-TRG-05: Entity State Update with Missing / None Attributes."""
    state1 = await mock_ha.set_state("climate.split_no_attrs", "cool", attributes={})
    assert state1.attributes == {}
    val1 = state1.attributes.get("hvac_action")
    assert val1 is None


@pytest.mark.tier2
async def test_partial_entity_unavailability_16_covers(mock_ha: MockHAServerAdapter):
    """E2E-T2-DAR-02: Partial Entity Unavailability in 16-Cover Array."""
    # 1 offline cover, 1 open cover, 14 closed covers
    covers = [f"cover.serranda_{i}" for i in range(1, 17)]
    for c in covers:
        await mock_ha.set_state(c, "closed")
    await mock_ha.set_state("cover.serranda_1", "unavailable")
    await mock_ha.set_state("cover.serranda_2", "open")

    all_states = await mock_ha.get_all_states()
    open_covers = []
    for s in all_states:
        if s.entity_id.startswith("cover.serranda_"):
            if s.state == "unavailable":
                continue  # Ignore offline entity safely
            if s.state == "open":
                open_covers.append(s.entity_id)

    assert len(open_covers) == 1
    assert open_covers[0] == "cover.serranda_2"


@pytest.mark.tier2
async def test_high_frequency_event_burst_concurrency(mock_ha: MockHAServerAdapter):
    """E2E-T2-HAC-05: High-Frequency Event Burst Concurrency (100 Events / 100ms)."""
    tasks = [
        mock_ha.set_state(f"sensor.sensor_{i % 20}", f"value_{i}")
        for i in range(100)
    ]
    await asyncio.gather(*tasks)

    all_states = await mock_ha.get_all_states()
    sensor_states = [s for s in all_states if s.entity_id.startswith("sensor.sensor_")]
    assert len(sensor_states) == 20


@pytest.mark.tier2
async def test_ambiguous_verbal_response_classification(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-VCF-01: Ambiguous Verbal Response Classification (CLARIFY State)."""
    call_id = "test_ambiguous_clarify_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Trigger action proposal
    await android_client.send_user_transcript("Inserisci l'allarme")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # Send ambiguous response
    await android_client.send_user_transcript("Non saprei, forse")
    clarify_frame = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert "non ho capito se confermi" in clarify_frame["text"].lower()

    await android_client.hang_up()


@pytest.mark.tier2
async def test_contradictory_in_utterance_confirmation(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T2-VCF-04: Contradictory In-Utterance Confirmation Phrases."""
    call_id = "test_contradictory_vcf_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Propose action
    await android_client.send_user_transcript("Inserisci l'allarme")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # Contradictory utterance with trailing negation
    await android_client.send_user_transcript("Sì, ma in realtà no, lascia stare")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert "annullat" in reply["text"].lower()

    # Ensure no alarm arm service was executed
    for call in mock_ha.get_executed_services():
        assert call.get("domain") != "alarm_control_panel"

    await android_client.hang_up()


@pytest.mark.tier2
async def test_unrelated_command_spoken_during_pending_confirmation(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T2-VCF-05: Unrelated Command Spoken During Pending Confirmation."""
    call_id = "test_unrelated_command_002"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Propose alarm action
    await android_client.send_user_transcript("Inserisci allarme")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # User speaks unrelated command
    await android_client.send_user_transcript("Che tempo fa oggi?")
    resp = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert resp["sender"] == "assistant"

    await android_client.hang_up()


@pytest.mark.tier2
async def test_user_reverses_confirmation_decision_mid_utterance(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T2-E2E-03: User Reverses Confirmation Decision Mid-Utterance."""
    call_id = "test_reversal_mid_utterance"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Propose cover action
    await android_client.send_user_transcript("Chiudi la serranda della sala")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # Reversal mid-utterance
    await android_client.send_user_transcript("Sì... no aspetta, non chiuderla!")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)
    assert "annullat" in reply["text"].lower()

    # Ensure no cover service was executed
    for call in mock_ha.get_executed_services():
        assert call.get("domain") != "cover"

    await android_client.hang_up()


@pytest.mark.tier2
async def test_concurrency_conflict_simultaneous_trigger_updates(rest_client: httpx.AsyncClient):
    """E2E-T2-API-05: Concurrency Conflict on Simultaneous Trigger Updates."""
    # Create rule first
    await rest_client.post("/api/triggers", json={
        "id": "rule_race_test",
        "name": "Initial Name",
        "enabled": True,
        "priority": "low",
        "conditions": [],
    })

    # Execute 10 simultaneous updates
    tasks = [
        rest_client.put("/api/triggers/rule_race_test", json={"name": f"Updated Name {i}"})
        for i in range(10)
    ]
    responses = await asyncio.gather(*tasks)
    for r in responses:
        assert r.status_code == 200

    # Ensure rule is in a valid state
    final_resp = await rest_client.get("/api/triggers/rule_race_test")
    assert final_resp.status_code == 200
    assert "Updated Name" in final_resp.json()["name"]
