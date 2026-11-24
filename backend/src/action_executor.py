"""Verbal Confirmation Protocol & Safety State Machine for Home Assistant Actions."""

import logging
import re
import time
from typing import Any, Dict, List, Optional

from src.ha_client import HAClientBase
from src.models import (
    ActionDefinition,
    ActionExecutionState,
    ActionSafetyLevel,
    ConfirmationIntent,
    ServiceCallRequest,
    ServiceCallResult,
)

logger = logging.getLogger(__name__)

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


def parse_confirmation_intent(text: str) -> ConfirmationIntent:
    """Parse natural language user speech for confirmation intent.

    Rule: Negative intent takes absolute priority over affirmative tokens to
    prevent catastrophic accidents (e.g. 'No, non spegnerlo' matches both 'no'
    and 'spegni' -> must return NEGATIVE).

    Exception: Hedging expressions (forse, vediamo, non so, magari) combined
    with only weak negatives (più tardi, later) are classified as AMBIGUOUS,
    since the user is hesitating rather than clearly refusing.
    """
    if not text or not text.strip():
        return ConfirmationIntent.AMBIGUOUS

    cleaned = text.strip()

    # 1. Check for hedging/uncertainty expressions
    has_hedging = bool(HEDGING_PATTERN.search(cleaned))

    # Special domain exception: "Sì, annulla l'irrigazione" where "annulla irrigazione" confirms stopping the schedule
    if re.search(r"\b(?:s[iì]|yes)\b.*?\bannulla\s+(?:l'|la\s+|il\s+)?irrigazione\b", cleaned, re.IGNORECASE):
        return ConfirmationIntent.AFFIRMATIVE

    # 2. Evaluate Negative Tokens (Negation Precedence Safety Invariant)
    if NEGATIVE_PATTERN.search(cleaned):
        # If hedging is present and no strong negative, treat as ambiguous
        if has_hedging and not STRONG_NEGATIVE_PATTERN.search(cleaned):
            return ConfirmationIntent.AMBIGUOUS
        return ConfirmationIntent.NEGATIVE

    # 3. Detect Negation Modifier preceding affirmative tokens (e.g. 'non confermo', 'don't execute')
    if NEGATED_AFFIRMATIVE_PATTERN.search(cleaned):
        if has_hedging and not STRONG_NEGATIVE_PATTERN.search(cleaned):
            return ConfirmationIntent.AMBIGUOUS
        return ConfirmationIntent.NEGATIVE

    # 4. Evaluate Affirmative Tokens Second
    if AFFIRMATIVE_PATTERN.search(cleaned):
        if has_hedging:
            # Hedging overrides affirmative to AMBIGUOUS unless unequivocal double affirmation is present
            if DOUBLE_AFFIRMATIVE_PATTERN.search(cleaned):
                return ConfirmationIntent.AFFIRMATIVE
            return ConfirmationIntent.AMBIGUOUS
        return ConfirmationIntent.AFFIRMATIVE

    # 5. Ambiguous Fallback
    return ConfirmationIntent.AMBIGUOUS


class ActionExecutor:
    """State machine governing safety classification, verbal confirmation,
    and dispatch of Home Assistant actions, with native multi-action support.
    """

    def __init__(
        self,
        ha_client: HAClientBase,
        confirmation_timeout_seconds: float = 30.0,
        auto_execute_standard: bool = True,
    ):
        self.ha_client = ha_client
        self.confirmation_timeout_seconds = confirmation_timeout_seconds
        self.auto_execute_standard = auto_execute_standard

        self.state: ActionExecutionState = ActionExecutionState.IDLE
        self.current_action: Optional[ActionDefinition] = None
        self.pending_actions: List[ActionDefinition] = []
        self.executed_actions: List[ActionDefinition] = []
        self.proposed_at: Optional[float] = None
        self.last_result: Optional[ServiceCallResult] = None

    def classify_safety(self, action: ActionDefinition) -> ActionSafetyLevel:
        """Classify action into one of three safety tiers."""
        if action.requires_confirmation:
            return ActionSafetyLevel.CRITICAL

        # Check compound services if present
        if getattr(action, "services", None) and action.services:
            if not action.requires_confirmation:
                return ActionSafetyLevel.STANDARD
            for req in action.services:
                if req.requires_confirmation or req.domain in {"alarm_control_panel", "lock"}:
                    return ActionSafetyLevel.CRITICAL
                if f"{req.domain}.{req.service}" in {"cover.open_cover", "cover.close_cover", "climate.turn_off"}:
                    return ActionSafetyLevel.CRITICAL

        if not action.service or action.service == "none" or action.service.startswith("notify"):
            if not getattr(action, "services", None):
                return ActionSafetyLevel.INFORMATIONAL

        parts = action.service.split(".", 1) if action.service else ["", ""]
        domain = parts[0].lower()
        service_name = parts[1].lower() if len(parts) > 1 else ""
        full_service = f"{domain}.{service_name}"

        if domain in {"alarm_control_panel", "lock"}:
            return ActionSafetyLevel.CRITICAL
        if full_service in {
            "cover.open_cover",
            "cover.close_cover",
            "climate.turn_off",
        }:
            return ActionSafetyLevel.CRITICAL

        return ActionSafetyLevel.STANDARD

    async def propose_action(
        self, action: ActionDefinition
    ) -> ActionExecutionState:
        """Propose an action for execution."""
        if self.state == ActionExecutionState.AWAITING_CONFIRMATION:
            self.pending_actions.append(action)
            return self.state

        self.current_action = action
        self.pending_actions = [action]
        self.executed_actions = []
        self.proposed_at = time.time()
        safety = self.classify_safety(action)

        if safety == ActionSafetyLevel.INFORMATIONAL and not getattr(action, "services", None):
            self.state = ActionExecutionState.EXECUTED
            self.last_result = ServiceCallResult(
                success=True, result={"status": "informational_only"}
            )
            self.executed_actions = [action]
            return self.state

        if safety == ActionSafetyLevel.CRITICAL or not self.auto_execute_standard:
            self.state = ActionExecutionState.AWAITING_CONFIRMATION
            return self.state

        # Standard auto-execution
        self.state = ActionExecutionState.EXECUTING
        return await self._dispatch_execution()

    async def propose_compound_action(
        self, actions: List[ActionDefinition]
    ) -> ActionExecutionState:
        """Propose a list of compound actions for coordinated execution."""
        if not actions:
            return self.state

        self.current_action = actions[0]
        self.pending_actions = list(actions)
        self.executed_actions = []
        self.proposed_at = time.time()

        # If any action in the batch is CRITICAL, the whole batch requires confirmation
        any_critical = any(
            self.classify_safety(a) == ActionSafetyLevel.CRITICAL for a in actions
        )

        if any_critical or not self.auto_execute_standard:
            self.state = ActionExecutionState.AWAITING_CONFIRMATION
            return self.state

        self.state = ActionExecutionState.EXECUTING
        return await self._dispatch_execution()

    async def process_user_speech(self, text: str) -> ActionExecutionState:
        """Process incoming verbal response when awaiting confirmation."""
        if self.state != ActionExecutionState.AWAITING_CONFIRMATION:
            return self.state

        intent = parse_confirmation_intent(text)
        if intent == ConfirmationIntent.AFFIRMATIVE:
            self.state = ActionExecutionState.EXECUTING
            return await self._dispatch_execution()
        elif intent == ConfirmationIntent.NEGATIVE:
            self.state = ActionExecutionState.CANCELLED
            self.pending_actions.clear()
            self.last_result = ServiceCallResult(
                success=False, error="Action cancelled by user"
            )
            return self.state
        else:
            # Ambiguous remains awaiting confirmation
            return self.state

    async def timeout_confirmation(self) -> ActionExecutionState:
        """Invoked when confirmation window expires."""
        if self.state == ActionExecutionState.AWAITING_CONFIRMATION:
            self.state = ActionExecutionState.TIMEOUT
            self.pending_actions.clear()
            self.last_result = ServiceCallResult(
                success=False, error="Confirmation timed out"
            )
        return self.state

    async def _dispatch_execution(self) -> ActionExecutionState:
        """Execute service(s) on HA client and update state."""
        actions_to_run = list(self.pending_actions)
        if not actions_to_run and self.current_action:
            actions_to_run = [self.current_action]

        self.executed_actions = []
        overall_success = True
        last_res = None

        for action in actions_to_run:
            # Handle compound ActionDefinition.services if present
            if getattr(action, "services", None) and action.services:
                for req in action.services:
                    svc_data = dict(req.service_data)
                    if req.target_entities and "entity_id" not in svc_data:
                        if len(req.target_entities) == 1:
                            svc_data["entity_id"] = req.target_entities[0]
                        else:
                            svc_data["entity_id"] = req.target_entities
                    last_res = await self.ha_client.call_service(req.domain, req.service, svc_data)
                    if not getattr(last_res, "success", True):
                        overall_success = False
                self.executed_actions.append(action)
                continue

            if not action.service or action.service == "none":
                self.executed_actions.append(action)
                continue

            parts = action.service.split(".", 1)
            domain = parts[0]
            service = parts[1] if len(parts) > 1 else ""

            service_data = dict(action.service_data)
            if (
                action.target_entities
                and "entity_id" not in service_data
                and "target_entities" not in service_data
            ):
                if len(action.target_entities) == 1:
                    service_data["entity_id"] = action.target_entities[0]
                else:
                    service_data["entity_id"] = action.target_entities

            last_res = await self.ha_client.call_service(domain, service, service_data)
            if not getattr(last_res, "success", True):
                overall_success = False
            self.executed_actions.append(action)

        if overall_success:
            self.last_result = last_res or ServiceCallResult(success=True, result={})
            self.state = ActionExecutionState.EXECUTED
        else:
            err_msg = getattr(last_res, "error", None) or "Service execution failed"
            err_res = getattr(last_res, "result", None) or {}
            self.last_result = ServiceCallResult(success=False, error=err_msg, result=err_res)
            self.state = ActionExecutionState.FAILED
        return self.state

    def reset(self) -> None:
        """Reset state machine to initial IDLE state."""
        self.state = ActionExecutionState.IDLE
        self.current_action = None
        self.pending_actions.clear()
        self.executed_actions.clear()
        self.proposed_at = None
        self.last_result = None
