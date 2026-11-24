import pytest

from hacall.confirm import Intent, parse_confirmation_intent

A, N, M = Intent.AFFIRMATIVE, Intent.NEGATIVE, Intent.AMBIGUOUS


@pytest.mark.parametrize("text,expected", [
    ("sì", A), ("sì, procedi", A), ("va bene, fallo", A),
    ("no", N), ("no, non spegnerlo", N), ("lascia stare", N), ("aspetta", N), ("non confermo", N),
    ("forse", M), ("", M), ("boh, più tardi", M),
])
def test_intent(text, expected):
    assert parse_confirmation_intent(text) is expected
