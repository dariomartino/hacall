"""Feature 4: Dario's Preconfigured Triggers (T1-DAR) Test Cases."""
import pytest
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier1
async def test_dario_trigger_gree_ac_away(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-DAR-01: Preconfigured Rule: Gree AC Left On When Away."""
    # Set Gree AC on and Dario away
    await mock_ha.set_state("climate.gree_ac_sala_sala", "cool")
    await mock_ha.set_state("person.dario", "not_home")

    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "gree_ac_away"
    assert msg.priority == "high"
    assert "clima" in msg.prompt.lower() or "climatizzatori" in msg.prompt.lower() or "clima" in msg.title.lower()


@pytest.mark.tier1
async def test_dario_trigger_alarmo_disarmed(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-DAR-02: Preconfigured Rule: Alarmo Disarmed When Away."""
    # Set Alarmo disarmed and Dario away
    await mock_ha.set_state("alarm_control_panel.casa", "disarmed")
    await mock_ha.set_state("person.dario", "not_home")

    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "alarmo_disarmed_away"
    assert msg.priority == "high"
    assert "allarme" in msg.prompt.lower() or "allarme" in msg.title.lower()


@pytest.mark.tier1
async def test_dario_trigger_covers_rain_night(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-DAR-03: Preconfigured Rule: Shutters Open During Rain or Night."""
    await mock_ha.set_state("cover.serranda_sala_grande", "open")
    await mock_ha.set_state("sun.sun", "below_horizon")

    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "covers_open_rain_or_night"
    assert msg.priority == "medium"
    assert "serranda" in msg.prompt.lower() or "serrande" in msg.title.lower()


@pytest.mark.tier1
async def test_dario_trigger_laundry_completed(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-DAR-04: Preconfigured Rule: Laundry Cycle Completed."""
    await mock_ha.set_state("input_select.fase_lavasciuga", "Finito")

    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "laundry_cycle_finished"
    assert msg.priority == "low"
    assert "lavasciuga" in msg.prompt.lower() or "lavatrice" in msg.prompt.lower() or "bucato" in msg.prompt.lower()


@pytest.mark.tier1
async def test_dario_trigger_night_motion_alert(
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T1-DAR-05: Preconfigured Rule: Night Motion Alert During Sleep."""
    await mock_ha.set_state("input_boolean.hup_dormo", "on")
    await mock_ha.set_state("binary_sensor.motion_corridoio_xiaomi_occupancy", "on")

    msg = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert msg.rule_id == "night_motion_sleep_mode"
    assert msg.priority == "critical"
    assert "movimento" in msg.prompt.lower() or "movimento" in msg.title.lower() or "sicurezza" in msg.prompt.lower()
