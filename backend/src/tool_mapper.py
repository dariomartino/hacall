"""Tool mapping and parsing Home Assistant service calls."""

import logging
from typing import Any, Dict, List, Optional
from src.models import ActionDefinition, ServiceCallRequest, ToolCall

logger = logging.getLogger(__name__)

# Security-critical domains that ALWAYS mandate verbal confirmation
CRITICAL_DOMAINS = {
    "alarm_control_panel",
    "lock",
}

CRITICAL_SERVICES = {
    "cover.close_cover",
    "cover.open_cover",
    "climate.turn_off",  # High-impact thermal change
}


def parse_tool_call(
    tool_call: ToolCall,
    allowed_actions: Optional[List[ActionDefinition]] = None,
) -> ServiceCallRequest:
    """Parses a model tool call into a validated ServiceCallRequest."""
    raw_name = tool_call.name
    arguments = dict(tool_call.arguments or {})

    # 1. Resolve domain and service
    if "__" in raw_name:
        domain, service = raw_name.split("__", 1)
    elif "." in raw_name:
        domain, service = raw_name.split(".", 1)
    elif raw_name == "call_service":
        domain = arguments.pop("domain", "")
        service = arguments.pop("service", "")
    else:
        domain = "homeassistant"
        service = raw_name

    full_service = f"{domain}.{service}"

    # 2. Extract target entities
    target_entities: List[str] = []
    if "entity_id" in arguments:
        eid = arguments["entity_id"]
        if isinstance(eid, list):
            target_entities.extend(eid)
        elif isinstance(eid, str):
            target_entities.append(eid)
    elif "target_entities" in arguments:
        target_entities.extend(arguments["target_entities"])

    # 3. Match against allowed actions
    matched_action: Optional[ActionDefinition] = None
    requires_confirmation = False
    action_id = None
    action_name = None

    if allowed_actions:
        for action in allowed_actions:
            if action.service == full_service:
                matched_action = action
                action_id = action.id
                action_name = action.name
                if action.requires_confirmation:
                    requires_confirmation = True
                if not target_entities and action.target_entities:
                    target_entities = list(action.target_entities)
                # Merge pre-configured service_data
                for k, v in action.service_data.items():
                    if k not in arguments:
                        arguments[k] = v
                break

    # 4. Mandatory safety override for critical domains and services
    if domain in CRITICAL_DOMAINS or full_service in CRITICAL_SERVICES:
        requires_confirmation = True

    return ServiceCallRequest(
        call_id=tool_call.id,
        domain=domain,
        service=service,
        service_data=arguments,
        target_entities=target_entities,
        requires_confirmation=requires_confirmation,
        action_id=action_id,
        action_name=action_name,
        description=matched_action.description if matched_action else None,
    )
