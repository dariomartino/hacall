"""Data models for HA Voice Call backend."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Union
import uuid
from pydantic import BaseModel, Field, field_validator


class ConditionOperator(str, Enum):
    """Operators supported for trigger condition evaluations."""

    EQ = "eq"
    NEQ = "neq"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    NOT_IN = "not_in"
    TEMPLATE = "template"


class ConditionType(str, Enum):
    """Condition types."""

    STATE = "state"
    NUMERIC = "numeric"
    TEMPLATE = "template"


class Priority(str, Enum):
    """Priority levels for triggers and calls."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Alias for compatibility with architecture specs
TriggerPriority = Priority


class CallStatus(str, Enum):
    """Lifecycle states of a voice call session."""

    IDLE = "idle"
    TRIGGERED = "triggered"
    DISPATCHED = "dispatched"
    RINGING = "ringing"
    CONNECTED = "connected"
    CONVERSING = "conversing"
    CONFIRMING_ACTION = "confirming_action"
    EXECUTING_ACTION = "executing_action"
    COMPLETED = "completed"
    REJECTED = "rejected"
    MISSED = "missed"
    FAILED = "failed"


class EntityState(BaseModel):
    """Representation of a Home Assistant entity state."""

    entity_id: str
    state: str
    attributes: Dict[str, Any] = Field(default_factory=dict)
    last_changed: Optional[datetime] = None
    last_updated: Optional[datetime] = None


class ServiceCallRequest(BaseModel):
    """Validated request to execute a Home Assistant service."""

    call_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    domain: str
    service: str
    service_data: Dict[str, Any] = Field(default_factory=dict)
    target_entities: List[str] = Field(default_factory=list)
    requires_confirmation: bool = False
    action_id: Optional[str] = None
    action_name: Optional[str] = None
    description: Optional[str] = None


class ActionDefinition(BaseModel):
    """Definition of an actionable Home Assistant service invocation."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    service: str
    service_data: Dict[str, Any] = Field(default_factory=dict)
    target_entities: List[str] = Field(default_factory=list)
    requires_confirmation: bool = False
    description: Optional[str] = None
    services: List[ServiceCallRequest] = Field(default_factory=list)


class AIPromptTemplate(BaseModel):
    """Prompt template for AI conversational agent."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    rule_id: Optional[str] = None
    system_prompt: Optional[str] = None
    user_prompt_template: str
    available_actions: List[str] = Field(default_factory=list)


class TriggerCondition(BaseModel):
    """Individual condition within a trigger rule."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    rule_id: Optional[str] = None
    entity_id: str
    condition_type: ConditionType = ConditionType.STATE
    operator: ConditionOperator = ConditionOperator.EQ
    value: Any = None
    for_seconds: Optional[int] = 0
    attribute: Optional[str] = None


class TriggerRule(BaseModel):
    """Rule that monitors HA entities and triggers voice calls."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    description: Optional[str] = None
    enabled: bool = True
    priority: Priority = Priority.MEDIUM
    conditions: List[TriggerCondition] = Field(default_factory=list)
    prompt_template: Optional[AIPromptTemplate] = None
    allowed_actions: List[ActionDefinition] = Field(default_factory=list)
    cooldown_seconds: int = 300
    last_triggered_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TriggerRuleCreate(BaseModel):
    """Payload to create a new trigger rule."""

    id: Optional[str] = None
    name: str
    description: Optional[str] = None
    enabled: bool = True
    priority: Priority = Priority.MEDIUM
    conditions: List[TriggerCondition] = Field(default_factory=list)
    prompt_template: Optional[AIPromptTemplate] = None
    prompt: Optional[str] = Field(default=None, max_length=65536)
    allowed_actions: List[ActionDefinition] = Field(default_factory=list)
    cooldown_seconds: int = 300

    @field_validator("prompt_template", mode="before")
    @classmethod
    def parse_prompt_template(cls, v: Any) -> Any:
        if isinstance(v, str):
            return AIPromptTemplate(user_prompt_template=v)
        return v


class TriggerRuleUpdate(BaseModel):
    """Payload to update an existing trigger rule."""

    name: Optional[str] = None
    description: Optional[str] = None
    enabled: Optional[bool] = None
    priority: Optional[Priority] = None
    conditions: Optional[List[TriggerCondition]] = None
    prompt_template: Optional[AIPromptTemplate] = None
    allowed_actions: Optional[List[ActionDefinition]] = None
    cooldown_seconds: Optional[int] = None


class ServiceCallResult(BaseModel):
    """Result of an executed Home Assistant service call."""

    success: bool
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class CallRecord(BaseModel):
    """Historical record of a voice call session."""

    call_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    rule_id: Optional[str] = None
    rule_name: Optional[str] = None
    priority: Priority = Priority.MEDIUM
    status: CallStatus = CallStatus.IDLE
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    duration_seconds: int = 0
    transcripts: List[Dict[str, Any]] = Field(default_factory=list)
    actions_executed: List[Dict[str, Any]] = Field(default_factory=list)
    error_message: Optional[str] = None


# ---------------------------------------------------------------------------
# Milestone 2 Models: AI, Streaming, Actions & FCM
# ---------------------------------------------------------------------------


class ChatRole(str, Enum):
    """Message roles for conversational AI context."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ToolCall(BaseModel):
    """Structured tool or function call emitted by an LLM."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str  # Format: "domain__service" (e.g. "climate__turn_off")
    arguments: Dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    """Normalized chat message for AI provider interactions."""

    role: ChatRole
    content: Optional[str] = None
    tool_calls: Optional[List[ToolCall]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


class AIResponse(BaseModel):
    """Complete response returned by an AI provider."""

    content: Optional[str] = None
    tool_calls: List[ToolCall] = Field(default_factory=list)
    finish_reason: Optional[str] = "stop"  # "stop", "tool_calls", "length"
    provider_name: Optional[str] = None
    raw_response: Optional[Dict[str, Any]] = None


class AIStreamChunk(BaseModel):
    """Incremental chunk emitted during streaming chat completions."""

    delta_content: Optional[str] = None
    delta_tool_calls: Optional[List[ToolCall]] = None
    is_final: bool = False
    finish_reason: Optional[str] = None


class ActionSafetyLevel(str, Enum):
    """Safety classification tier for Home Assistant actions."""

    CRITICAL = "critical"
    STANDARD = "standard"
    INFORMATIONAL = "informational"


class ActionExecutionState(str, Enum):
    """Lifecycle states of the verbal confirmation state machine."""

    IDLE = "idle"
    PROPOSED = "proposed"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    EXECUTING = "executing"
    EXECUTED = "executed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class ConfirmationIntent(str, Enum):
    """Parsed confirmation intent from natural language speech."""

    AFFIRMATIVE = "affirmative"
    NEGATIVE = "negative"
    AMBIGUOUS = "ambiguous"


class FCMTokenRequest(BaseModel):
    """Request payload to register an FCM device token."""

    token: str = Field(..., min_length=1)
    device_name: Optional[str] = "Android Device"


class FCMTokenResponse(BaseModel):
    """Response returned upon successful FCM token registration."""

    status: str = "registered"
    token: str
    device_name: str


class ActionExecuteRequest(BaseModel):
    """Request payload for direct action execution via REST API."""

    service: Optional[str] = None
    service_data: Dict[str, Any] = Field(default_factory=dict)
    target_entity: Optional[str] = None


class AddonConfigUpdate(BaseModel):
    """Request payload for updating add-on configuration."""

    default_ai_provider: Optional[str] = None
    ha_url: Optional[str] = None
    ha_token: Optional[str] = None
    gemini_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    local_model_url: Optional[str] = None
    audio_sample_rate: Optional[int] = None
    log_level: Optional[str] = None
    is_mock_mode: Optional[bool] = None
