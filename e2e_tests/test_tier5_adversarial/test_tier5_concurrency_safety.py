"""Tier 5 Adversarial Hardening: Concurrency & State Machine Safety.

Stress-tests:
- E2E-T5-CON-01: Simultaneous Triggers Colliding While Call Is Active (Priority Queuing & Safety)
- E2E-T5-CON-02: Rapid Back-to-Back FCM Push Flood (10 Triggers Burst in 50ms)
- E2E-T5-CON-03: Compound Action Partial Failure Handling & Honest Status Reporting
- E2E-T5-CON-04: Simultaneous WebSocket Disconnect and Confirmation Expiry Race Condition
"""
import asyncio
import pytest
from src.action_executor import ActionExecutionState, ActionExecutor
from src.models import ActionDefinition, ServiceCallRequest, ServiceCallResult
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_fcm_receiver import MockFCMReceiver
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier5
async def test_simultaneous_critical_trigger_during_active_low_priority_call(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
    android_client: MockAndroidClient,
):
    """E2E-T5-CON-01: A Critical trigger (e.g. Kumquat flood) firing during an active Low call."""
    mock_fcm.clear()
    active_call_id = "test_active_low_call_001"
    await android_client.connect(call_id=active_call_id)
    await android_client.send_call_start(call_id=active_call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Trigger critical Kumquat flood emergency while active call is in session
    await mock_ha.set_state("binary_sensor.antiallagamento_vaso_kumquat_alarm_1", "on")

    # Critical push notification must be dispatched with critical priority
    critical_push = await mock_fcm.wait_for_incoming_call(timeout=5.0)
    assert critical_push.priority == "critical"
    assert critical_push.rule_id == "kumquat_flood_alarm"
    assert critical_push.call_id != active_call_id

    # Active call remains connected without crashing
    assert android_client.is_connected is True
    await android_client.hang_up()


@pytest.mark.tier5
async def test_rapid_back_to_back_fcm_triggers_burst(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    mock_fcm: MockFCMReceiver,
):
    """E2E-T5-CON-02: Rapid burst of 10 trigger state changes within 50ms."""
    mock_fcm.clear()
    # Rapid state changes across 10 entities
    tasks = [
        mock_ha.set_state(f"sensor.burst_sensor_{i}", "active")
        for i in range(10)
    ]
    await asyncio.gather(*tasks)

    # Server should survive without unhandled exception or deadlock
    cm = backend_server.app.state.call_manager
    assert cm is not None
    active_sessions = cm.get_active_sessions()
    assert isinstance(active_sessions, list)


@pytest.mark.tier5
async def test_compound_action_partial_failure_reporting(mock_ha: MockHAServerAdapter):
    """E2E-T5-CON-03: When one service in a compound action fails, overall result must not falsely claim success."""
    executor = ActionExecutor(ha_client=mock_ha, auto_execute_standard=True)

    # Configure mock HA client: alarm arms successfully, but light toggle fails
    original_call_service = mock_ha.call_service

    async def selective_call_service(domain: str, service: str, data: dict):
        if domain == "light":
            return ServiceCallResult(success=False, error="Device unreachable HTTP 500")
        return await original_call_service(domain, service, data)

    mock_ha.call_service = selective_call_service

    compound_action = ActionDefinition(
        name="Security Compound Action",
        service="compound.security",
        requires_confirmation=False,
        services=[
            ServiceCallRequest(domain="alarm_control_panel", service="arm_away", service_data={"entity_id": "alarm_control_panel.casa"}),
            ServiceCallRequest(domain="light", service="turn_on", service_data={"entity_id": "light.giardino"}),
        ]
    )

    state = await executor.propose_action(compound_action)
    assert state in (ActionExecutionState.EXECUTED, ActionExecutionState.FAILED)

    # Safety Invariant: The overall execution result MUST reflect that a partial failure occurred!
    assert executor.last_result is not None
    assert executor.last_result.success is False, \
        "DEFECT: Compound action reported success=True despite child service 'light.turn_on' failing!"


@pytest.mark.tier5
async def test_simultaneous_disconnect_and_timeout_race(backend_server: E2EBackendServer):
    """E2E-T5-CON-04: Concurrent session termination and timeout sweeper execution."""
    cm = backend_server.app.state.call_manager
    session = await cm.create_session(call_id="race_session_001")

    # Race: end_session from client hangup vs check_unanswered_timeouts sweeper
    res1, res2 = await asyncio.gather(
        cm.end_session("race_session_001", reason="user_hangup"),
        cm.check_unanswered_timeouts(max_age_seconds=0.0),
        return_exceptions=True
    )

    assert not isinstance(res1, Exception)
    assert not isinstance(res2, Exception)
    assert cm.get_session("race_session_001") is None
