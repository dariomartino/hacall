import re
from enum import Enum


class Intent(Enum):
    AFFIRMATIVE = "affirmative"
    NEGATIVE = "negative"
    AMBIGUOUS = "ambiguous"


# Regex Patterns for Multilingual NLP Confirmation (Italian + English)
AFFIRMATIVE_PATTERN = re.compile(
    r"\b("
    # Italian affirmative tokens
    r"s[iì]|confermo|conferma|procedi|esegui|fallo|chiudi|spegni|attiva|apri|accendi|"
    r"certamente|certo|esatto|d['\s]?accordo|va\s+bene|fai\s+pure|vai\s+avanti|volentieri|perfetto|"
    # English affirmative tokens
    r"yes|yeah|yep|sure|proceed|execute|confirm|confirmed|do\s+it|turn\s+off|turn\s+on|"
    r"close\s+it|open\s+it|go\s+ahead|ok|okay|absolutely|please\s+do|affirmative"
    r")\b",
    re.IGNORECASE,
)

# Unequivocal double affirmation required to overcome hesitation/hedging
DOUBLE_AFFIRMATIVE_PATTERN = re.compile(
    r"\b("
    r"(?:s[iì]|yes)\s+(?:confermo|conferma|procedi|esegui|fallo|confirm|proceed|execute)|"
    r"(?:confermo|conferma|confirm)\s+(?:s[iì]|yes|procedi|esegui|proceed|execute)|"
    r"(?:certo|certamente|sure)\s+(?:confermo|conferma|procedi|esegui|confirm|proceed)"
    r")\b",
    re.IGNORECASE,
)

NEGATIVE_PATTERN = re.compile(
    r"\b("
    # Italian negative tokens & clitic verbs
    r"no|non\s+farlo|non\s+lo\s+fare|annulla|annullare|"
    r"non\s+spegner(e|lo|la|li|le)|non\s+chiuder(e|lo|la|li|le)|non\s+aprir(e|lo|la|li|le)|"
    r"non\s+accender(e|lo|la|li|le)|non\s+attivar(e|lo|la|li|le)|non\s+eseguir(e|lo|la|li|le)|"
    r"non\s+procedere|non\s+conferma(re)?|"
    r"non\s+va\s+bene|non\s+(?:sono\s+)?d['\s]?accordo|"
    r"fermati|ferma|lascia\s+stare|lascia\s+perdere|aspetta|stop|negativo|rifiuta|non\s+adesso|pi[uù]\s+tardi|"
    r"assolutamente\s+no|nemmeno\s+per\s+sogno|manco\s+per\s+sogno|scordatelo|"
    r"lascia(lo|la|li|le)?\s+(acceso|accesa|spento|spenta|aperto|aperta|chiuso|chiusa|cos[iì]|com['\s]?è)|lascia\s+cos[iì]|"
    # English negative tokens
    r"nope|nah|cancel|abort|don['\s]?t\s+do\s+it|do\s+not(\s+do\s+it)?|wait|hold\s+on|negative|reject|not\s+now|nevermind|never\s+mind|later|"
    r"don['\s]?t\s+(confirm|execute|proceed|turn|close|open)|do\s+not\s+(confirm|execute|proceed|turn|close|open)|absolutely\s+not"
    r")\b",
    re.IGNORECASE,
)

# Negation modifier preceding affirmative verbs within 1-3 words
NEGATED_AFFIRMATIVE_PATTERN = re.compile(
    r"\b(non|don['\s]?t|do\s+not|never|not)\s+(?:\w+\s+){0,2}("
    r"s[iì]|confermo|conferma|confermare|procedi|procedere|esegui|eseguire|fallo|"
    r"chiudi|chiudere|spegni|spegnere|attiva|attivare|apri|aprire|accendi|accendere|"
    r"va\s+bene|bene|d['\s]?accordo|fai\s+pure|vai\s+avanti|"
    r"yes|yeah|confirm|confirmed|execute|proceed|do\s+it|turn\s+on|turn\s+off|close|open"
    r")\b",
    re.IGNORECASE,
)

# Hedging/uncertainty patterns that override weak negatives (e.g. "più tardi")
# and signal ambiguity rather than a clear negative intent
HEDGING_PATTERN = re.compile(
    r"\b("
    r"forse|magari|vediamo|non\s+so|non\s+saprei|boh|mah|dipende|maybe|perhaps|"
    r"not\s+sure|i\s+don['\s]?t\s+know|let\s+me\s+think|possibly"
    r")\b",
    re.IGNORECASE,
)

# Strong explicit negatives that override hedging (user clearly refuses)
STRONG_NEGATIVE_PATTERN = re.compile(
    r"\b("
    r"no|non\s+farlo|non\s+lo\s+fare|annulla|annullare|fermati|ferma|stop|"
    r"non\s+spegner(e|lo|la|li|le)|non\s+chiuder(e|lo|la|li|le)|non\s+aprir(e|lo|la|li|le)|"
    r"non\s+accender(e|lo|la|li|le)|non\s+attivar(e|lo|la|li|le)|non\s+eseguir(e|lo|la|li|le)|"
    r"non\s+procedere|non\s+conferma(re)?|"
    r"non\s+va\s+bene|non\s+(?:sono\s+)?d['\s]?accordo|"
    r"assolutamente\s+no|nemmeno\s+per\s+sogno|manco\s+per\s+sogno|scordatelo|"
    r"lascia\s+stare|lascia\s+perdere|negativo|rifiuta|"
    r"nope|nah|cancel|abort|don['\s]?t\s+do\s+it|do\s+not|negative|reject|"
    r"don['\s]?t\s+(confirm|execute|proceed|turn|close|open)|do\s+not\s+(confirm|execute|proceed)|absolutely\s+not"
    r")\b",
    re.IGNORECASE,
)


def parse_confirmation_intent(text: str) -> Intent:
    """Parse natural language user speech for confirmation intent.

    Rule: Negative intent takes absolute priority over affirmative tokens to
    prevent catastrophic accidents (e.g. 'No, non spegnerlo' matches both 'no'
    and 'spegni' -> must return NEGATIVE).

    Exception: Hedging expressions (forse, vediamo, non so, magari) combined
    with only weak negatives (più tardi, later) are classified as AMBIGUOUS,
    since the user is hesitating rather than clearly refusing.
    """
    if not text or not text.strip():
        return Intent.AMBIGUOUS

    cleaned = text.strip()

    # 1. Check for hedging/uncertainty expressions
    has_hedging = bool(HEDGING_PATTERN.search(cleaned))

    # 2. Evaluate Negative Tokens (Negation Precedence Safety Invariant)
    if NEGATIVE_PATTERN.search(cleaned):
        # If hedging is present and no strong negative, treat as ambiguous
        if has_hedging and not STRONG_NEGATIVE_PATTERN.search(cleaned):
            return Intent.AMBIGUOUS
        return Intent.NEGATIVE

    # 3. Detect Negation Modifier preceding affirmative tokens (e.g. 'non confermo', 'don't execute')
    if NEGATED_AFFIRMATIVE_PATTERN.search(cleaned):
        if has_hedging and not STRONG_NEGATIVE_PATTERN.search(cleaned):
            return Intent.AMBIGUOUS
        return Intent.NEGATIVE

    # 4. Evaluate Affirmative Tokens Second
    if AFFIRMATIVE_PATTERN.search(cleaned):
        if has_hedging:
            # Hedging overrides affirmative to AMBIGUOUS unless unequivocal double affirmation is present
            if DOUBLE_AFFIRMATIVE_PATTERN.search(cleaned):
                return Intent.AFFIRMATIVE
            return Intent.AMBIGUOUS
        return Intent.AFFIRMATIVE

    # 5. Ambiguous Fallback
    return Intent.AMBIGUOUS

