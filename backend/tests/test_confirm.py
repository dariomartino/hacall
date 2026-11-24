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
