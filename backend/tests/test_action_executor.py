"""Unit tests for Action Executor, Verbal Confirmation Protocol, and Safety State Machine."""

import pytest
from src.action_executor import ActionExecutor, parse_confirmation_intent
from src.ha_client import MockHAClient
from src.models import (
    ActionDefinition,
    ActionExecutionState,
    ActionSafetyLevel,
    ConfirmationIntent,
)


# ---------------------------------------------------------------------------
# Safety Classification Tests
# ---------------------------------------------------------------------------


def test_safety_classification_alarm_critical(action_executor: ActionExecutor):
    act = ActionDefinition(name="Arm", service="alarm_control_panel.arm_away")
    assert action_executor.classify_safety(act) == ActionSafetyLevel.CRITICAL


def test_safety_classification_lock_critical(action_executor: ActionExecutor):
    act = ActionDefinition(name="Unlock", service="lock.unlock")
    assert action_executor.classify_safety(act) == ActionSafetyLevel.CRITICAL


def test_safety_classification_cover_critical(action_executor: ActionExecutor):
    act_close = ActionDefinition(name="Close", service="cover.close_cover")
    act_open = ActionDefinition(name="Open", service="cover.open_cover")
    assert action_executor.classify_safety(act_close) == ActionSafetyLevel.CRITICAL
    assert action_executor.classify_safety(act_open) == ActionSafetyLevel.CRITICAL


def test_safety_classification_climate_turn_off_critical(action_executor: ActionExecutor):
    act = ActionDefinition(name="Turn Off AC", service="climate.turn_off")
    assert action_executor.classify_safety(act) == ActionSafetyLevel.CRITICAL


def test_safety_classification_light_standard(action_executor: ActionExecutor):
    act = ActionDefinition(name="Light On", service="light.turn_on")
    assert action_executor.classify_safety(act) == ActionSafetyLevel.STANDARD


def test_safety_classification_switch_standard(action_executor: ActionExecutor):
    act = ActionDefinition(name="Switch Off", service="switch.turn_off")
    assert action_executor.classify_safety(act) == ActionSafetyLevel.STANDARD


def test_safety_classification_explicit_flag_override(action_executor: ActionExecutor):
    act = ActionDefinition(name="Light Custom", service="light.turn_on", requires_confirmation=True)
    assert action_executor.classify_safety(act) == ActionSafetyLevel.CRITICAL


def test_safety_classification_informational(action_executor: ActionExecutor):
    act1 = ActionDefinition(name="Info", service="")
    act2 = ActionDefinition(name="Info", service="none")
    act3 = ActionDefinition(name="Notify", service="notify.mobile_app")
    assert action_executor.classify_safety(act1) == ActionSafetyLevel.INFORMATIONAL
    assert action_executor.classify_safety(act2) == ActionSafetyLevel.INFORMATIONAL
    assert action_executor.classify_safety(act3) == ActionSafetyLevel.INFORMATIONAL


# ---------------------------------------------------------------------------
# Natural Language Verbal Confirmation Parser Tests
# ---------------------------------------------------------------------------


def test_affirmation_italian_tokens():
    tokens = ["sì", "si", "confermo", "procedi", "esegui", "fallo", "chiudi", "spegni", "d'accordo", "va bene", "ok", "perfetto"]
    for t in tokens:
        assert parse_confirmation_intent(t) == ConfirmationIntent.AFFIRMATIVE, f"Failed on token: {t}"


def test_affirmation_english_tokens():
    tokens = ["yes", "yeah", "yep", "sure", "proceed", "execute", "confirm", "do it", "turn off", "ok", "go ahead"]
    for t in tokens:
        assert parse_confirmation_intent(t) == ConfirmationIntent.AFFIRMATIVE, f"Failed on token: {t}"


def test_affirmation_in_sentence():
    assert parse_confirmation_intent("sì per favore spegnilo pure") == ConfirmationIntent.AFFIRMATIVE
    assert parse_confirmation_intent("yes please proceed with that right now") == ConfirmationIntent.AFFIRMATIVE


def test_negation_italian_tokens():
    tokens = ["no", "annulla", "fermati", "lascia stare", "non farlo", "aspetta", "stop", "non adesso"]
    for t in tokens:
        assert parse_confirmation_intent(t) == ConfirmationIntent.NEGATIVE, f"Failed on token: {t}"


def test_negation_english_tokens():
    tokens = ["no", "nope", "cancel", "stop", "abort", "don't do it", "wait", "negative", "not now"]
    for t in tokens:
        assert parse_confirmation_intent(t) == ConfirmationIntent.NEGATIVE, f"Failed on token: {t}"


def test_negation_precedence_over_affirmative():
    # Crucial safety invariant: negation must override affirmative words in the same phrase
    assert parse_confirmation_intent("no, non spegnerlo") == ConfirmationIntent.NEGATIVE
    assert parse_confirmation_intent("aspetta non chiudere le serrande") == ConfirmationIntent.NEGATIVE
    assert parse_confirmation_intent("no do not turn off the lights") == ConfirmationIntent.NEGATIVE


def test_ambiguous_tokens():
    assert parse_confirmation_intent("che ore sono?") == ConfirmationIntent.AMBIGUOUS
    assert parse_confirmation_intent("forse più tardi vediamo") == ConfirmationIntent.AMBIGUOUS
    assert parse_confirmation_intent("") == ConfirmationIntent.AMBIGUOUS


# ---------------------------------------------------------------------------
# State Machine Lifecycle & Execution Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_state_machine_propose_critical_awaits_confirmation(action_executor: ActionExecutor):
    act = ActionDefinition(name="Allarme Casa", service="alarm_control_panel.arm_away", requires_confirmation=True)
    state = await action_executor.propose_action(act)
    assert state == ActionExecutionState.AWAITING_CONFIRMATION
    assert action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION
    assert len(action_executor.ha_client.executed_services) == 0


@pytest.mark.asyncio
async def test_state_machine_affirmative_executes(action_executor: ActionExecutor, mock_ha_client: MockHAClient):
    await mock_ha_client.set_state("climate.gree_ac_sala_sala", "cool")
    act = ActionDefinition(
        name="Spegni Clima",
        service="climate.turn_off",
        target_entities=["climate.gree_ac_sala_sala"],
    )

    await action_executor.propose_action(act)
    assert action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION

    state = await action_executor.process_user_speech("Sì confermo procedi pure")
    assert state == ActionExecutionState.EXECUTED
    assert action_executor.last_result.success is True

    # Side effect verified in MockHAClient
    st = await mock_ha_client.get_state("climate.gree_ac_sala_sala")
    assert st.state == "off"


@pytest.mark.asyncio
async def test_state_machine_negative_cancels(action_executor: ActionExecutor, mock_ha_client: MockHAClient):
    await mock_ha_client.set_state("climate.gree_ac_sala_sala", "cool")
    act = ActionDefinition(
        name="Spegni Clima",
        service="climate.turn_off",
        target_entities=["climate.gree_ac_sala_sala"],
    )

    await action_executor.propose_action(act)
    assert action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION

    state = await action_executor.process_user_speech("No lascia stare")
    assert state == ActionExecutionState.CANCELLED
    assert action_executor.last_result.success is False

    # State unchanged!
    st = await mock_ha_client.get_state("climate.gree_ac_sala_sala")
    assert st.state == "cool"


@pytest.mark.asyncio
async def test_state_machine_timeout_cancels(action_executor: ActionExecutor):
    act = ActionDefinition(name="Allarme", service="alarm_control_panel.arm_away")
    await action_executor.propose_action(act)

    state = await action_executor.timeout_confirmation()
    assert state == ActionExecutionState.TIMEOUT
    assert action_executor.last_result.success is False
    assert "timed out" in action_executor.last_result.error


@pytest.mark.asyncio
async def test_state_machine_standard_auto_executes(action_executor: ActionExecutor, mock_ha_client: MockHAClient):
    await mock_ha_client.set_state("light.sala", "off")
    act = ActionDefinition(
        name="Accendi Luce",
        service="light.turn_on",
        target_entities=["light.sala"],
        requires_confirmation=False,
    )

    state = await action_executor.propose_action(act)
    assert state == ActionExecutionState.EXECUTED
    assert (await mock_ha_client.get_state("light.sala")).state == "on"
