"""Domain assertions and validation helpers for E2E testing."""
import uuid
from typing import Any, Dict, List, Optional


def assert_valid_uuid(val: str, field_name: str = "ID") -> None:
    """Asserts that val is a valid non-empty UUID string."""
    assert val, f"{field_name} must not be empty"
    try:
        uuid_obj = uuid.UUID(str(val))
        assert str(uuid_obj) == str(val).lower(), f"{field_name} '{val}' is not normalized UUID"
    except ValueError as e:
        raise AssertionError(f"Expected valid UUID for {field_name}, got '{val}': {e}")


def assert_fcm_payload(
    payload: Dict[str, Any],
    expected_rule_id: Optional[str] = None,
    expected_priority: Optional[str] = None,
) -> None:
    """Validates structure and required fields of an incoming VoIP FCM push notification."""
    data = payload.get("data", payload)
    assert data.get("type") == "incoming_call", f"Expected type 'incoming_call', got {data.get('type')}"
    assert_valid_uuid(data.get("call_id"), "call_id")
    assert "prompt" in data, "FCM data must include 'prompt'"
    assert "title" in data, "FCM data must include 'title'"
    
    if expected_rule_id:
        assert data.get("rule_id") == expected_rule_id, (
            f"Expected rule_id '{expected_rule_id}', got '{data.get('rule_id')}'"
        )
    if expected_priority:
        assert data.get("priority") == expected_priority, (
            f"Expected priority '{expected_priority}', got '{data.get('priority')}'"
        )


def assert_control_frame(frame: Dict[str, Any], expected_type: str) -> None:
    """Asserts that a JSON control frame matches the expected type and schema."""
    assert isinstance(frame, dict), f"Control frame must be a dict, got {type(frame)}"
    assert frame.get("type") == expected_type, (
        f"Expected frame type '{expected_type}', got '{frame.get('type')}'"
    )


def assert_service_executed(
    executed_services: List[Dict[str, Any]],
    domain: str,
    service: str,
    entity_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Asserts that a specific Home Assistant service was executed."""
    matching = []
    for call in executed_services:
        if call.get("domain") == domain and call.get("service") == service:
            if not entity_id or call.get("service_data", {}).get("entity_id") == entity_id:
                matching.append(call)
    assert len(matching) > 0, (
        f"Expected service call {domain}.{service} (entity={entity_id}) was not executed. "
        f"Recorded services: {executed_services}"
    )
    return matching[-1]
