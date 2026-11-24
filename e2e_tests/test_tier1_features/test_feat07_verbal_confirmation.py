"""Feature 7: Verbal Confirmation Protocol (T1-VCF) Test Cases."""
import pytest
import httpx
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier1
async def test_critical_action_confirmation_flagging(
    backend_server: E2EBackendServer,
    android_client: MockAndroidClient,
):
    """E2E-T1-VCF-01: Critical Action Confirmation Flagging."""
    call_id = "vcf_test_call_01"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Propose critical action
    await android_client.send_user_transcript("Inserisci l'allarme totale")
    frame = await android_client.wait_for_frame("action_proposed", timeout=5.0)

    assert frame["type"] == "action_proposed"
    assert frame["requires_confirmation"] is True
    assert "alarm_control_panel" in frame["service"]
    await android_client.hang_up()


@pytest.mark.tier1
async def test_affirmative_verbal_confirmation_execution(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T1-VCF-02: Affirmative Verbal Confirmation Handling."""
    call_id = "vcf_test_call_02"
    await mock_ha.set_state("climate.gree_ac_sala_sala", "cool")

    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Request action
    await android_client.send_user_transcript("Spegni il clima della sala")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # Affirmative confirmation
    await android_client.send_user_transcript("Sì, confermo procedi.")
    exec_frame = await android_client.wait_for_frame("action_executed", timeout=5.0)

    assert exec_frame["type"] == "action_executed"
    assert exec_frame["status"] == "success"
    mock_ha.assert_service_called("climate", "turn_off", "climate.gree_ac_sala_sala")
    await android_client.hang_up()


@pytest.mark.tier1
async def test_negative_verbal_confirmation_cancellation(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T1-VCF-03: Negative Verbal Confirmation Handling."""
    call_id = "vcf_test_call_03"
    await mock_ha.set_state("alarm_control_panel.casa", "disarmed")

    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Request action
    await android_client.send_user_transcript("Inserisci allarme")
    await android_client.wait_for_frame("action_proposed", timeout=5.0)

    # Clear frame buffer to receive cancellation transcript rather than initial prompt
    android_client.received_control_frames.clear()

    # Negative confirmation
    await android_client.send_user_transcript("No, annulla per favore.")
    reply_frame = await android_client.wait_for_frame("transcription", timeout=5.0)

    assert "annullat" in reply_frame["text"].lower()
    # Ensure service was NOT called
    for call in mock_ha.get_executed_services():
        assert not (call["domain"] == "alarm_control_panel" and call["service"] == "arm_away")
    await android_client.hang_up()


@pytest.mark.tier1
async def test_non_critical_action_immediate_execution(
    rest_client: httpx.AsyncClient,
    mock_ha: MockHAServerAdapter,
):
    """E2E-T1-VCF-04: Non-Critical Action Immediate Execution."""
    await mock_ha.set_state("light.ingresso", "off")
    resp = await rest_client.post("/api/actions/execute", json={
        "service": "light.turn_on",
        "service_data": {"entity_id": "light.ingresso"}
    })
    assert resp.status_code == 200
    assert resp.json()["status"] in ("ok", "success")
    mock_ha.assert_service_called("light", "turn_on", "light.ingresso")


@pytest.mark.tier1
async def test_action_proposed_and_executed_frame_dispatch(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T1-VCF-05: WebSocket action_proposed and action_executed Frame Dispatch."""
    call_id = "vcf_test_call_05"
    await mock_ha.set_state("cover.serranda_sala_grande", "open")

    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    await android_client.send_user_transcript("Chiudi la serranda della sala grande")
    prop = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert prop["type"] == "action_proposed"
    assert "cover" in prop["service"]

    await android_client.send_user_transcript("Confermo")
    exec_f = await android_client.wait_for_frame("action_executed", timeout=5.0)
    assert exec_f["type"] == "action_executed"
    assert exec_f["status"] == "success"
    await android_client.hang_up()
