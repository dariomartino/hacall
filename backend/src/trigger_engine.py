"""Trigger evaluation engine for Home Assistant voice calls."""

import asyncio
from datetime import datetime, timezone
import logging
import time
from typing import Any, Callable, Coroutine, Dict, List, Optional
from jinja2 import BaseLoader, Environment

from src.ha_client import HAClientBase
from src.models import (
    ConditionOperator,
    ConditionType,
    EntityState,
    Priority,
    TriggerCondition,
    TriggerRule,
)

logger = logging.getLogger(__name__)

TriggerFiredCallback = Callable[[TriggerRule, Dict[str, Any]], Coroutine[Any, Any, None]]


class TriggerEngine:
    """Evaluates rules against Home Assistant entity states with duration and cooldown logic."""

    def __init__(self, ha_client: HAClientBase):
        self.ha_client = ha_client
        self.rules: Dict[str, TriggerRule] = {}
        self.condition_start_times: Dict[str, datetime] = {}
        self._condition_met_since: Dict[str, float] = {}
        self._duration_tasks: Dict[str, asyncio.Task] = {}
        self._last_triggered_monotonic: Dict[str, float] = {}
        self._on_trigger_callbacks: List[TriggerFiredCallback] = []
        self._jinja_env = Environment(loader=BaseLoader())
        self.ha_client.subscribe_state_changes(self.handle_state_change)

    def register_rule(self, rule: TriggerRule) -> None:
        """Register a new or updated trigger rule."""
        self.rules[rule.id] = rule

    def unregister_rule(self, rule_id: str) -> None:
        """Unregister a rule and cancel any pending timers."""
        self._cancel_duration_task(rule_id)
        self.rules.pop(rule_id, None)

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> None:
        """Enable or disable a rule, cancelling pending tasks if disabled."""
        if rule_id in self.rules:
            self.rules[rule_id].enabled = enabled
            if not enabled:
                self._cancel_duration_task(rule_id)

    def on_trigger(self, callback: TriggerFiredCallback) -> None:
        """Register callback invoked when a trigger rule fires."""
        self._on_trigger_callbacks.append(callback)

    def _cancel_duration_task(self, rule_id: str) -> None:
        if rule_id in self._duration_tasks:
            task = self._duration_tasks.pop(rule_id)
            if not task.done():
                task.cancel()
        self._condition_met_since.pop(rule_id, None)

    def evaluate_condition_operator(
        self,
        actual_val: Any,
        operator: ConditionOperator,
        target_val: Any,
        context: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Evaluate a single operator comparison safely."""
        if actual_val is None:
            if operator == ConditionOperator.NOT_IN:
                return True
            return False

        # Boolean or string equality
        if operator == ConditionOperator.EQ:
            try:
                return float(actual_val) == float(target_val)
            except (ValueError, TypeError):
                pass
            return str(actual_val).strip().lower() == str(target_val).strip().lower()

        elif operator == ConditionOperator.NEQ:
            return not self.evaluate_condition_operator(actual_val, ConditionOperator.EQ, target_val, context)

        # Numeric comparisons
        elif operator in (
            ConditionOperator.GT,
            ConditionOperator.GTE,
            ConditionOperator.LT,
            ConditionOperator.LTE,
        ):
            try:
                num_actual = float(actual_val)
                num_target = float(target_val)
                if operator == ConditionOperator.GT:
                    return num_actual > num_target
                elif operator == ConditionOperator.GTE:
                    return num_actual >= num_target
                elif operator == ConditionOperator.LT:
                    return num_actual < num_target
                elif operator == ConditionOperator.LTE:
                    return num_actual <= num_target
            except (ValueError, TypeError):
                # Non-numeric states like 'unavailable', 'unknown' gracefully return False
                return False

        # Set / list membership
        elif operator == ConditionOperator.IN:
            actual_norm = str(actual_val).strip().lower()
            if isinstance(target_val, (list, tuple, set)):
                return any(actual_norm == str(item).strip().lower() for item in target_val)
            elif isinstance(target_val, str) and "," in target_val:
                items = [x.strip().lower() for x in target_val.split(",")]
                return actual_norm in items
            return actual_norm == str(target_val).strip().lower()

        elif operator == ConditionOperator.NOT_IN:
            return not self.evaluate_condition_operator(actual_val, ConditionOperator.IN, target_val, context)

        # Template evaluation
        elif operator == ConditionOperator.TEMPLATE:
            try:
                tpl = self._jinja_env.from_string(str(target_val))
                render_context = {
                    "value": actual_val,
                    "state": str(actual_val),
                    "context": context or {},
                }
                if context:
                    render_context.update(context)
                rendered = tpl.render(render_context).strip().lower()
                return rendered in ("true", "1", "yes", "on")
            except Exception as e:
                logger.warning(f"Error evaluating template condition: {e}")
                return False

        return False

    async def evaluate_condition(
        self,
        condition: TriggerCondition,
        current_time: Optional[datetime] = None,
    ) -> bool:
        """Evaluate a single condition against current HA client state."""
        state_obj = await self.ha_client.get_state(condition.entity_id)
        if not state_obj:
            self.condition_start_times.pop(condition.id, None)
            return False

        actual_val = (
            state_obj.attributes.get(condition.attribute)
            if condition.attribute
            else state_obj.state
        )

        matches = self.evaluate_condition_operator(
            actual_val, condition.operator, condition.value
        )

        now = current_time or datetime.now(timezone.utc)
        if not matches:
            self.condition_start_times.pop(condition.id, None)
            return False

        # Duration persistence tracking for synchronous / simulated clock
        if condition.for_seconds and condition.for_seconds > 0:
            if condition.id not in self.condition_start_times:
                self.condition_start_times[condition.id] = now
                return False
            elapsed = (now - self.condition_start_times[condition.id]).total_seconds()
            return elapsed >= condition.for_seconds

        return True

    async def evaluate_rule(
        self,
        rule: TriggerRule,
        current_time: Optional[datetime] = None,
    ) -> bool:
        """Evaluate all conditions of a rule and check cooldown."""
        if not rule.enabled:
            return False

        now = current_time or datetime.now(timezone.utc)
        if rule.last_triggered_at:
            elapsed = (now - rule.last_triggered_at).total_seconds()
            if elapsed < rule.cooldown_seconds:
                return False

        for cond in rule.conditions:
            cond_satisfied = await self.evaluate_condition(cond, current_time=now)
            if not cond_satisfied:
                return False

        return True

    def _is_on_cooldown(self, rule: TriggerRule, current_time: Optional[datetime] = None) -> bool:
        """Check if rule is currently suppressed by cooldown."""
        if rule.cooldown_seconds <= 0:
            return False

        if current_time and rule.last_triggered_at:
            elapsed = (current_time - rule.last_triggered_at).total_seconds()
            return elapsed < rule.cooldown_seconds

        mono_last = self._last_triggered_monotonic.get(rule.id)
        if mono_last is not None:
            elapsed = time.monotonic() - mono_last
            return elapsed < rule.cooldown_seconds

        return False

    async def _dispatch_trigger(self, rule: TriggerRule, context: Dict[str, Any]) -> None:
        """Mark rule triggered and fire callbacks."""
        now_dt = datetime.now(timezone.utc)
        rule.last_triggered_at = now_dt
        self._last_triggered_monotonic[rule.id] = time.monotonic()

        for cb in list(self._on_trigger_callbacks):
            try:
                await cb(rule, context)
            except Exception as e:
                logger.error(f"Error in trigger callback for rule '{rule.id}': {e}")

    async def _duration_worker(self, rule: TriggerRule, duration_seconds: int, context: Dict[str, Any]) -> None:
        """Worker task that sleeps for duration_seconds and fires if condition remains satisfied."""
        try:
            await asyncio.sleep(duration_seconds)
            self._duration_tasks.pop(rule.id, None)

            if not rule.enabled or rule.id not in self.rules:
                return

            # Re-evaluate all conditions after duration sleep
            for cond in rule.conditions:
                state_obj = await self.ha_client.get_state(cond.entity_id)
                if not state_obj:
                    return
                val = state_obj.attributes.get(cond.attribute) if cond.attribute else state_obj.state
                if not self.evaluate_condition_operator(val, cond.operator, cond.value):
                    return

            if not self._is_on_cooldown(rule):
                await self._dispatch_trigger(rule, context)
        except asyncio.CancelledError:
            pass

    async def handle_state_change(
        self,
        new_state: EntityState,
        old_state: Optional[EntityState],
        current_time: Optional[datetime] = None,
    ) -> None:
        """Reactive event handler invoked whenever HA state updates."""
        affected_rules = [
            rule
            for rule in self.rules.values()
            if any(cond.entity_id == new_state.entity_id for cond in rule.conditions)
        ]

        now_dt = current_time or datetime.now(timezone.utc)

        for rule in affected_rules:
            if not rule.enabled:
                continue

            # Check if all conditions match right now (without duration requirement)
            all_match_now = True
            max_duration = 0
            for cond in rule.conditions:
                st = await self.ha_client.get_state(cond.entity_id)
                if not st:
                    all_match_now = False
                    break
                val = st.attributes.get(cond.attribute) if cond.attribute else st.state
                if not self.evaluate_condition_operator(val, cond.operator, cond.value):
                    all_match_now = False
                    break
                if cond.for_seconds and cond.for_seconds > max_duration:
                    max_duration = cond.for_seconds

            context = {
                "entity_id": new_state.entity_id,
                "new_state": new_state.state,
                "old_state": old_state.state if old_state else None,
                "timestamp": now_dt.isoformat(),
            }

            if all_match_now:
                if max_duration > 0:
                    if rule.id not in self._duration_tasks:
                        self._condition_met_since[rule.id] = time.monotonic()
                        self._duration_tasks[rule.id] = asyncio.create_task(
                            self._duration_worker(rule, max_duration, context)
                        )
                else:
                    if not self._is_on_cooldown(rule, current_time=current_time):
                        await self._dispatch_trigger(rule, context)
            else:
                # Condition became false: cancel any active timer task (flapping protection)
                self._cancel_duration_task(rule.id)

    async def manual_trigger(self, rule_id: str) -> bool:
        """Manually fire a rule, bypassing cooldown (e.g. for testing)."""
        rule = self.rules.get(rule_id)
        if not rule:
            return False
        context = {
            "entity_id": rule.conditions[0].entity_id if rule.conditions else "manual",
            "manual": True,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await self._dispatch_trigger(rule, context)
        return True
