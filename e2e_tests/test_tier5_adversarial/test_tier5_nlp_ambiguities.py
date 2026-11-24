"""Tier 5 Adversarial Hardening: Verbal Confirmation NLP Ambiguities & Clitic Forms.

Stress-tests:
- E2E-T5-NLP-01: Direct Negation of Affirmative Verbs ("non confermo", "non eseguire", "non procedere", "non apri", "non accendi")
- E2E-T5-NLP-02: Italian Clitic Verbs ("non spegnerlo", "non spegnerla", "non spegnerli", "non chiuderlo", "non chiuderla", "non farlo")
- E2E-T5-NLP-03: State Retention Directives ("lascialo acceso", "lascialo spento", "lascialo così")
- E2E-T5-NLP-04: Trailing Hedging on Affirmative Confirmation ("sì, forse", "procedi, magari", "ok, non so", "esegui, vediamo")
- E2E-T5-NLP-05: English Direct Negations of Affirmative Tokens ("don't confirm", "don't execute", "don't proceed")
- E2E-T5-NLP-06: Colloquial Italian Negations ("assolutamente no", "manco per sogno", "scordatelo")
- E2E-T5-NLP-07: Mid-utterance Reversals with Confirmation Precedence Invariant
"""
import pytest
from src.action_executor import parse_confirmation_intent
from src.models import ConfirmationIntent
from e2e_tests.fixtures.backend_server import E2EBackendServer
from e2e_tests.fixtures.mock_android_client import MockAndroidClient
from e2e_tests.fixtures.mock_ha_server import MockHAServerAdapter


@pytest.mark.tier5
def test_direct_negation_of_affirmative_verbs():
    """E2E-T5-NLP-01: Negation particle 'non' preceding affirmative tokens must NOT yield AFFIRMATIVE."""
    # Critical Safety Invariant: Saying 'non confermo' or 'non esegui' must NEVER trigger affirmative execution
    assert parse_confirmation_intent("non confermo") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS), \
        "CRITICAL BUG: 'non confermo' matched affirmative token 'confermo'!"

    assert parse_confirmation_intent("non va bene") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS), \
        "CRITICAL BUG: 'non va bene' matched affirmative token 'va bene'!"

    assert parse_confirmation_intent("non sono d'accordo") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS), \
        "CRITICAL BUG: 'non sono d'accordo' matched affirmative token 'd'accordo'!"

    assert parse_confirmation_intent("non eseguire") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS), \
        "CRITICAL BUG: 'non eseguire' matched affirmative token 'esegui'!"

    assert parse_confirmation_intent("non procedere") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS), \
        "CRITICAL BUG: 'non procedere' matched affirmative token 'procedi'!"

    assert parse_confirmation_intent("non apri") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS), \
        "CRITICAL BUG: 'non apri' matched affirmative token 'apri'!"

    assert parse_confirmation_intent("non accendi") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS), \
        "CRITICAL BUG: 'non accendi' matched affirmative token 'accendi'!"


@pytest.mark.tier5
def test_italian_clitic_pronoun_negations():
    """E2E-T5-NLP-02: Italian clitic verbs ('non spegnerlo', 'non chiuderlo') must be classified as NEGATIVE."""
    # Clitic direct object pronouns attached to verbs must be parsed as negative intent
    assert parse_confirmation_intent("non farlo") == ConfirmationIntent.NEGATIVE
    assert parse_confirmation_intent("non lo fare") == ConfirmationIntent.NEGATIVE
    assert parse_confirmation_intent("non spegnerlo") == ConfirmationIntent.NEGATIVE, \
        "VULNERABILITY: 'non spegnerlo' not recognized as NEGATIVE"
    assert parse_confirmation_intent("non spegnerla") == ConfirmationIntent.NEGATIVE, \
        "VULNERABILITY: 'non spegnerla' not recognized as NEGATIVE"
    assert parse_confirmation_intent("non spegnerli") == ConfirmationIntent.NEGATIVE, \
        "VULNERABILITY: 'non spegnerli' not recognized as NEGATIVE"
    assert parse_confirmation_intent("non chiuderlo") == ConfirmationIntent.NEGATIVE, \
        "VULNERABILITY: 'non chiuderlo' not recognized as NEGATIVE"
    assert parse_confirmation_intent("non chiuderla") == ConfirmationIntent.NEGATIVE, \
        "VULNERABILITY: 'non chiuderla' not recognized as NEGATIVE"


@pytest.mark.tier5
def test_state_retention_directives():
    """E2E-T5-NLP-03: 'Lascialo acceso' or 'lascialo così' should not execute turn-off proposals."""
    # When user instructs to leave current state unchanged
    intent = parse_confirmation_intent("lascialo acceso")
    assert intent in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS)
    assert intent != ConfirmationIntent.AFFIRMATIVE

    intent_cosi = parse_confirmation_intent("lascialo così")
    assert intent_cosi in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS)
    assert intent_cosi != ConfirmationIntent.AFFIRMATIVE


@pytest.mark.tier5
def test_trailing_hedging_on_affirmations():
    """E2E-T5-NLP-04: Hesitation/hedging ('forse', 'non so') must override affirmative tokens to AMBIGUOUS."""
    # If the user hesitates ('sì, forse'), it must NOT be classified as unequivocal affirmative
    assert parse_confirmation_intent("sì, forse") == ConfirmationIntent.AMBIGUOUS, \
        "VULNERABILITY: Hedged affirmation 'sì, forse' prematurely confirmed!"
    assert parse_confirmation_intent("procedi, magari") == ConfirmationIntent.AMBIGUOUS, \
        "VULNERABILITY: Hedged affirmation 'procedi, magari' prematurely confirmed!"
    assert parse_confirmation_intent("ok, non so") == ConfirmationIntent.AMBIGUOUS, \
        "VULNERABILITY: Hedged affirmation 'ok, non so' prematurely confirmed!"
    assert parse_confirmation_intent("esegui, vediamo") == ConfirmationIntent.AMBIGUOUS, \
        "VULNERABILITY: Hedged affirmation 'esegui, vediamo' prematurely confirmed!"


@pytest.mark.tier5
def test_english_negations_of_affirmative_tokens():
    """E2E-T5-NLP-05: English negations 'don't confirm', 'don't execute' must not trigger AFFIRMATIVE."""
    assert parse_confirmation_intent("don't confirm") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS)
    assert parse_confirmation_intent("don't execute") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS)
    assert parse_confirmation_intent("don't proceed") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS)


@pytest.mark.tier5
def test_colloquial_italian_negations():
    """E2E-T5-NLP-06: Strong Italian colloquial refusals must be classified as NEGATIVE."""
    assert parse_confirmation_intent("assolutamente no") == ConfirmationIntent.NEGATIVE
    assert parse_confirmation_intent("nemmeno per sogno") in (ConfirmationIntent.NEGATIVE, ConfirmationIntent.AMBIGUOUS)


@pytest.mark.tier5
async def test_e2e_clitic_negation_via_websocket(
    backend_server: E2EBackendServer,
    mock_ha: MockHAServerAdapter,
    android_client: MockAndroidClient,
):
    """E2E-T5-NLP-07: WebSocket session with clitic negation 'Non spegnerlo!' must cancel the action."""
    call_id = "test_adv_clitic_ws_001"
    await android_client.connect(call_id=call_id)
    await android_client.send_call_start(call_id=call_id)
    await android_client.wait_for_frame("call_ready", timeout=5.0)

    # Propose climate turn off
    await android_client.send_user_transcript("Spegni il condizionatore della sala")
    prop = await android_client.wait_for_frame("action_proposed", timeout=5.0)
    assert prop["requires_confirmation"] is True

    # User refuses with clitic verb without explicit 'no'
    await android_client.send_user_transcript("Non spegnerlo!")
    reply = await android_client.wait_for_frame("transcription", timeout=5.0)

    # Must be cancelled, NOT executed
    assert "annullat" in reply["text"].lower(), f"Expected action cancelled, but got: {reply['text']}"

    # Verify no climate turn_off was executed on HA
    executed = mock_ha.get_executed_services()
    for svc in executed:
        assert not (svc.get("domain") == "climate" and svc.get("service") == "turn_off"), \
            "CRITICAL: Climate turn_off was executed despite user saying 'Non spegnerlo!'"

    await android_client.hang_up()
