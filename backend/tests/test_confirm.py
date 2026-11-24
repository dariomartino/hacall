import pytest

from hacall.confirm import Intent, parse_confirmation_intent

A, N, M = Intent.AFFIRMATIVE, Intent.NEGATIVE, Intent.AMBIGUOUS


@pytest.mark.parametrize("text,expected", [
    ("sì", A), ("sì, procedi", A), ("va bene, fallo", A),
    ("no", N), ("no, non spegnerlo", N), ("lascia stare", N), ("aspetta", N), ("non confermo", N),
    ("apri il garage", M), ("spegni il clima", M), ("turn off the lights", M),
    ("forse", M), ("", M), ("boh, più tardi", M),
])
def test_intent(text, expected):
    assert parse_confirmation_intent(text) is expected


def test_no_irrigation_special_case():
    # "annulla" is a plain negative now; the old hardcoded irrigation exception is gone
    assert parse_confirmation_intent("sì, annulla l'irrigazione") is N


@pytest.mark.parametrize("text", [
    "Come si chiama?", "Si può fare dopo?", "Chi si è avvicinato?",
    "Ok, ma prima dimmi chi c'è", "Certo, però aspettiamo", "Esatto?", "vai avanti a parlare",
    "sì?", "ok?",
])
def test_review_counterexamples_not_affirmative(text):
    assert parse_confirmation_intent(text) is not A


@pytest.mark.parametrize("text", [
    "si chiude da solo", "ok si", "sì, però dopo", "magari sì", "forse sì confermo",
    "sì ma aspetta", "confermo, prima però dimmi", "grazie", "sì, apri il garage",
    "dimmi sì", "ho detto sì?",
])
def test_conservative_non_affirmatives(text):
    assert parse_confirmation_intent(text) is not A


@pytest.mark.parametrize("text", [
    "sì", "Sì.", "si", "si.", "sì, procedi", "va bene, fallo", "confermo", "ok", "Ok!", "si confermo",
    "si, procedi", "sì confermo", "sì grazie", "certo", "d'accordo", "yes", "go ahead",
])
def test_positives(text):
    assert parse_confirmation_intent(text) is A
