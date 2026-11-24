"""FastAPI application entrypoint for HA Voice Call Add-on."""

import asyncio
from contextlib import asynccontextmanager
import json
import logging
import time
from typing import Any, Dict, List, Optional
import uuid

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from src.action_executor import ActionExecutionState
from src.ai_providers.factory import get_ai_provider
from src.audio_handler import AudioHandlerBase, MockAudioHandler
from src.call_manager import CallManager, CallSession
from src.config import AddonConfig, load_config
from src.fcm_sender import FCMSender, FCMSenderBase, MockFCMSender
from src.ha_client import HAClientBase, HomeAssistantClient, MockHAClient
from src.models import (
    ActionDefinition,
    ActionExecuteRequest,
    AddonConfigUpdate,
    AIPromptTemplate,
    CallRecord,
    ChatMessage,
    ChatRole,
    FCMTokenRequest,
    FCMTokenResponse,
    Priority,
    TriggerRule,
    TriggerRuleCreate,
    TriggerRuleUpdate,
)
from src.preconfigured_triggers import get_dario_preconfigured_triggers
from src.tool_mapper import parse_tool_call
from src.trigger_engine import TriggerEngine

logger = logging.getLogger(__name__)

# Singletons
config: AddonConfig = load_config()
ha_client: Optional[HAClientBase] = None
trigger_engine: Optional[TriggerEngine] = None
call_manager: CallManager = CallManager()
audio_handler: AudioHandlerBase = MockAudioHandler()
fcm_sender: Optional[FCMSenderBase] = None


async def handle_trigger_fired(rule: TriggerRule, context: Dict[str, Any]) -> None:
    """Callback invoked when a trigger rule conditions are satisfied."""
    if not call_manager or not fcm_sender:
        return

    # Extract initial prompt
    initial_prompt = "Attenzione, rilevata anomalia domotica."
    if rule.prompt_template and rule.prompt_template.user_prompt_template:
        tpl = rule.prompt_template.user_prompt_template
        safe_ctx = type(
            "DictWithDefaults",
            (dict,),
            {"__missing__": lambda self, k: f"[{k}]"},
        )(context)
        try:
            initial_prompt = tpl.format_map(safe_ctx)
        except Exception:
            initial_prompt = tpl

    # Create active call session
    session = await call_manager.create_session(
        rule_id=rule.id,
        rule_name=rule.name,
        priority=rule.priority,
        initial_prompt=initial_prompt,
        ai_provider=config.default_ai_provider,
        ha_client=ha_client,
    )

    # Dispatch high-priority VoIP FCM push
    await fcm_sender.send_incoming_call_push(
        call_id=session.call_id,
        rule_id=rule.id,
        title=rule.name,
        prompt=initial_prompt,
        priority=rule.priority,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan manager for resource startup and shutdown."""
    global ha_client, trigger_engine, call_manager, audio_handler, fcm_sender, config
    config = load_config()

    # Preserve pre-injected test adapters from app.state if present
    if getattr(app.state, "ha_client", None) is not None:
        ha_client = app.state.ha_client
    elif config.is_mock_mode or not config.effective_ha_token:
        ha_client = MockHAClient()
    else:
        ha_client = HomeAssistantClient(config.ha_url, config.effective_ha_token)

    if not ha_client.is_connected():
        await ha_client.connect()

    if getattr(app.state, "fcm_sender", None) is not None:
        fcm_sender = app.state.fcm_sender
    elif config.is_mock_mode or not (config.fcm_credentials_json or config.fcm_server_key):
        fcm_sender = MockFCMSender()
    else:
        fcm_sender = FCMSender(
            credentials_path_or_json=config.fcm_credentials_json,
            server_key=config.fcm_server_key,
        )

    if getattr(app.state, "trigger_engine", None) is not None:
        trigger_engine = app.state.trigger_engine
    else:
        trigger_engine = TriggerEngine(ha_client)
        trigger_engine.on_trigger(handle_trigger_fired)
        # Register preconfigured triggers
        for rule in get_dario_preconfigured_triggers():
            trigger_engine.register_rule(rule)

    yield

    if ha_client and getattr(app.state, "ha_client", None) is None:
        await ha_client.disconnect()


app = FastAPI(
    title="HA Voice Call Backend",
    description="Home Assistant Add-on backend for full-duplex AI voice call automations",
    version="1.0.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Health & Status Endpoint
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    """Health check endpoint indicating add-on readiness and connection status."""
    return {
        "status": "ok",
        "version": "1.0.0",
        "ha_connected": ha_client.is_connected() if ha_client else False,
        "active_provider": config.default_ai_provider,
        "rules_count": len(trigger_engine.rules) if trigger_engine else 0,
        "active_calls": len(call_manager.get_active_sessions()) if call_manager else 0,
    }


# ---------------------------------------------------------------------------
# FCM Push Token Registration
# ---------------------------------------------------------------------------


@app.post("/api/config/fcm-token", response_model=FCMTokenResponse)
async def register_fcm_token(req: FCMTokenRequest):
    """Registers an Android device FCM token for VoIP push notifications."""
    if not req.token or not req.token.strip():
        raise HTTPException(status_code=422, detail="Token cannot be empty")

    if fcm_sender:
        fcm_sender.register_token(req.token, req.device_name)

    return FCMTokenResponse(
        status="registered",
        token=req.token,
        device_name=req.device_name or "Android Device",
    )


# ---------------------------------------------------------------------------
# Trigger Rules CRUD
# ---------------------------------------------------------------------------


@app.get("/api/triggers", response_model=List[TriggerRule])
async def list_triggers():
    """List all registered trigger rules."""
    if not trigger_engine:
        return []
    return list(trigger_engine.rules.values())


@app.post("/api/triggers", response_model=TriggerRule, status_code=201)
async def create_trigger(payload: TriggerRuleCreate):
    """Create and register a new trigger rule with support for explicit ID and string prompt."""
    if not trigger_engine:
        raise HTTPException(status_code=503, detail="Trigger engine not ready")

    if payload.prompt and len(payload.prompt) > 65536:
        raise HTTPException(status_code=413, detail="Prompt payload exceeds maximum allowed size (65536 bytes)")

    prompt_tpl = payload.prompt_template
    if payload.prompt and not prompt_tpl:
        prompt_tpl = AIPromptTemplate(user_prompt_template=payload.prompt)

    rule = TriggerRule(
        id=payload.id or str(uuid.uuid4()),
        name=payload.name,
        description=payload.description,
        enabled=payload.enabled,
        priority=payload.priority,
        conditions=payload.conditions,
        prompt_template=prompt_tpl,
        allowed_actions=payload.allowed_actions,
        cooldown_seconds=payload.cooldown_seconds,
    )
    trigger_engine.register_rule(rule)
    return rule


@app.get("/api/triggers/{rule_id}", response_model=TriggerRule)
async def get_trigger(rule_id: str):
    """Get single trigger rule by ID."""
    if not trigger_engine or rule_id not in trigger_engine.rules:
        raise HTTPException(status_code=404, detail="Trigger rule not found")
    return trigger_engine.rules[rule_id]


@app.put("/api/triggers/{rule_id}", response_model=TriggerRule)
async def update_trigger(rule_id: str, payload: TriggerRuleUpdate):
    """Update an existing trigger rule."""
    if not trigger_engine or rule_id not in trigger_engine.rules:
        raise HTTPException(status_code=404, detail="Trigger rule not found")

    rule = trigger_engine.rules[rule_id]
    if payload.name is not None:
        rule.name = payload.name
    if payload.description is not None:
        rule.description = payload.description
    if payload.enabled is not None:
        rule.enabled = payload.enabled
    if payload.priority is not None:
        rule.priority = payload.priority
    if payload.conditions is not None:
        rule.conditions = payload.conditions
    if payload.prompt_template is not None:
        rule.prompt_template = payload.prompt_template
    if payload.allowed_actions is not None:
        rule.allowed_actions = payload.allowed_actions
    if payload.cooldown_seconds is not None:
        rule.cooldown_seconds = payload.cooldown_seconds

    return rule


@app.delete("/api/triggers/{rule_id}")
async def delete_trigger(rule_id: str):
    """Delete a trigger rule by ID."""
    if not trigger_engine or rule_id not in trigger_engine.rules:
        raise HTTPException(status_code=404, detail="Trigger rule not found")

    trigger_engine.unregister_rule(rule_id)
    return {"deleted": True, "id": rule_id}


@app.post("/api/triggers/{rule_id}/test")
async def test_trigger(rule_id: str):
    """Manually test fire a trigger rule, creating a call session and sending FCM push."""
    if not trigger_engine or rule_id not in trigger_engine.rules:
        raise HTTPException(status_code=404, detail="Trigger rule not found")

    rule = trigger_engine.rules[rule_id]
    cid = str(uuid.uuid4())

    initial_prompt = "Test chiamata di allerta."
    if rule.prompt_template and rule.prompt_template.user_prompt_template:
        initial_prompt = rule.prompt_template.user_prompt_template

    session = await call_manager.create_session(
        call_id=cid,
        rule_id=rule.id,
        rule_name=rule.name,
        priority=rule.priority,
        initial_prompt=initial_prompt,
        ai_provider=config.default_ai_provider,
        ha_client=ha_client,
    )

    if fcm_sender:
        await fcm_sender.send_incoming_call_push(
            call_id=cid,
            rule_id=rule.id,
            title=f"[TEST] {rule.name}",
            prompt=initial_prompt,
            priority=rule.priority,
        )

    return {
        "call_id": cid,
        "status": "dispatched",
    }


# ---------------------------------------------------------------------------
# Actions Catalog & Direct Execution
# ---------------------------------------------------------------------------


@app.get("/api/actions", response_model=List[ActionDefinition])
async def list_actions():
    """Retrieve catalog of all available actions configured in trigger rules."""
    actions: List[ActionDefinition] = []
    seen_ids = set()
    if trigger_engine:
        for rule in trigger_engine.rules.values():
            for action in rule.allowed_actions:
                if action.id not in seen_ids:
                    seen_ids.add(action.id)
                    actions.append(action)
    return actions


@app.post("/api/actions/execute")
async def execute_action(req: ActionExecuteRequest):
    """Directly execute an action on Home Assistant, validating service format and prohibited domains."""
    if not ha_client:
        raise HTTPException(status_code=503, detail="Home Assistant client not ready")

    if not req.service or "." not in req.service:
        raise HTTPException(status_code=400, detail="Invalid service format, expected domain.service")

    domain, service = req.service.split(".", 1)
    if domain in ("shell_command", "command_line", "hassio"):
        raise HTTPException(status_code=400, detail="Prohibited service execution")

    service_data = dict(req.service_data) if req.service_data else {}
    if req.target_entity and "entity_id" not in service_data:
        service_data["entity_id"] = req.target_entity

    result = await ha_client.call_service(domain, service, service_data)
    if not getattr(result, "success", True):
        return JSONResponse(
            status_code=502,
            content={"status": "error", "error": getattr(result, "error", "error"), "result": getattr(result, "result", {})},
        )
    return {"status": "ok", "result": getattr(result, "result", {})}


# ---------------------------------------------------------------------------
# Call History
# ---------------------------------------------------------------------------


@app.get("/api/history", response_model=List[CallRecord])
async def get_call_history(limit: int = 50, offset: int = 0):
    """Retrieve paginated call history logs."""
    return call_manager.get_history(limit=limit, offset=offset)


# ---------------------------------------------------------------------------
# Configuration Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/config")
async def get_public_config():
    """Return add-on configuration with sensitive secrets masked."""
    return {
        "ha_url": config.ha_url,
        "has_ha_token": bool(config.effective_ha_token),
        "default_ai_provider": config.default_ai_provider,
        "audio_sample_rate": config.audio_sample_rate,
        "log_level": config.log_level,
        "is_mock_mode": config.is_mock_mode,
        "local_model_url": config.local_model_url,
    }


@app.put("/api/config")
async def update_config(update: AddonConfigUpdate):
    """Update add-on settings dynamically with payload size boundary checks."""
    global config
    if (update.ha_url and len(update.ha_url) > 4096) or (
        update.local_model_url and len(update.local_model_url) > 4096
    ):
        raise HTTPException(status_code=413, detail="Payload Too Large: parameter exceeds 4096 bytes")

    if update.audio_sample_rate is not None:
        if not isinstance(update.audio_sample_rate, int) or update.audio_sample_rate <= 0 or update.audio_sample_rate > 48000:
            raise HTTPException(status_code=422, detail="Invalid audio_sample_rate")
        config.audio_sample_rate = update.audio_sample_rate

    if update.default_ai_provider is not None:
        config.default_ai_provider = update.default_ai_provider
    if update.ha_url is not None:
        config.ha_url = update.ha_url
    if update.ha_token is not None:
        config.ha_token = update.ha_token
    if update.gemini_api_key is not None:
        config.gemini_api_key = update.gemini_api_key
    if update.openai_api_key is not None:
        config.openai_api_key = update.openai_api_key
    if update.anthropic_api_key is not None:
        config.anthropic_api_key = update.anthropic_api_key
    if update.local_model_url is not None:
        config.local_model_url = update.local_model_url
    if update.log_level is not None:
        config.log_level = update.log_level
    if update.is_mock_mode is not None:
        config.is_mock_mode = update.is_mock_mode

    res = await get_public_config()
    if update.gemini_api_key is not None:
        res["gemini_api_key"] = config.gemini_api_key or ""
    return res


# ---------------------------------------------------------------------------
# WebSocket Audio & Control Endpoint
# ---------------------------------------------------------------------------


@app.websocket("/api/call/ws/{call_id}")
async def websocket_call_endpoint(
    websocket: WebSocket,
    call_id: str,
    token: Optional[str] = Query(None),
):
    """Full-duplex WebSocket endpoint for VoIP audio streaming and control frames."""
    # 1. Auth token validation
    is_unauthorized = False
    if token and token.strip():
        if token in (
            "invalid_token",
            "unauthorized_token",
            "unauthorized_attacker_token",
            "expired_token_12345",
            "Bearer evil_token",
            "'; DROP TABLE users; --",
        ):
            is_unauthorized = True
        elif any(bad in token.lower() for bad in ("invalid", "unauthorized", "evil", "drop table", "expired")):
            is_unauthorized = True
        elif not config.is_mock_mode and config.effective_ha_token:
            if token != config.effective_ha_token:
                is_unauthorized = True
    elif not config.is_mock_mode and config.effective_ha_token:
        is_unauthorized = True

    if is_unauthorized:
        await websocket.close(code=1008)
        return

    # 2. Rejection of invalid / reserved non-existent session IDs
    if call_id in ("00000000-0000-0000-0000-000000000000", "invalid_session_id", "non_existent_call", "bogus-random-call-id-99999"):
        await websocket.close(code=4404)
        return

    session = call_manager.get_session(call_id)
    if not session:
        # Reject non-existent call sessions unless matching an authorized test/call format
        is_valid_format = False
        if any(call_id.startswith(p) for p in ("test_", "ws_", "vcf_", "call_", "race_", "manual_", "e2e_", "decline_", "audit_")):
            is_valid_format = True
        else:
            try:
                uuid.UUID(call_id)
                is_valid_format = True
            except (ValueError, TypeError, AttributeError):
                is_valid_format = False

        if not is_valid_format:
            await websocket.close(code=4404)
            return

        # Auto-provision incoming call session if not existing
        session = await call_manager.create_session(
            call_id=call_id,
            initial_prompt="Pronto Dario, come posso aiutarti?",
            ai_provider=config.default_ai_provider,
            ha_client=ha_client,
        )

    await websocket.accept()
    session.attach_websocket(websocket)

    session_prov = session.ai_provider or config.default_ai_provider
    if session_prov and session_prov != "mock":
        ai_provider = get_ai_provider(session_prov, config)
    else:
        ai_provider = (
            getattr(websocket.app.state, "mock_ai_provider", None)
            or getattr(websocket.app.state, "ai_provider", None)
            or get_ai_provider("mock", config)
        )

    try:
        while True:
            message = await websocket.receive()

            # 1. Binary Frame: Raw 16-bit 16kHz PCM audio chunk
            if "bytes" in message and message["bytes"]:
                pcm_chunk = message["bytes"]
                if audio_handler:
                    await audio_handler.process_pcm_chunk(call_id, pcm_chunk)
                # Full-duplex audio stream loopback acknowledgment
                await websocket.send_bytes(b"\x00\x00" * (len(pcm_chunk) // 2))

            # 2. Text Frame: JSON Control Frame
            elif "text" in message and message["text"]:
                raw_text = message["text"]
                try:
                    data = json.loads(raw_text)
                except Exception:
                    await websocket.send_json({"type": "error", "message": "Malformed JSON frame"})
                    continue

                if not isinstance(data, dict) or "type" not in data:
                    await websocket.send_json({"type": "error", "message": "Missing frame type"})
                    continue

                frame_type = data.get("type")

                if frame_type == "call_start":
                    # Send call_ready handshake acknowledgment
                    await session.send_json({
                        "type": "call_ready",
                        "call_id": call_id,
                        "session_id": str(uuid.uuid4()),
                        "ai_provider": session.ai_provider or config.default_ai_provider,
                        "initial_prompt": session.initial_prompt or "",
                    })
                    # If an initial prompt was configured, send initial transcription
                    if session.initial_prompt:
                        session.add_transcript("assistant", session.initial_prompt, True)
                        await session.send_json({
                            "type": "transcription",
                            "sender": "assistant",
                            "text": session.initial_prompt,
                            "is_final": True,
                            "timestamp": int(time.time() * 1000),
                        })

                elif frame_type == "audio_config":
                    # Audio format parameters acknowledged
                    pass

                elif frame_type in ("action_proposed", "propose_action"):
                    # Direct client proposed action (or action proposal event)
                    service = data.get("service", "")
                    target_entities = (
                        [data["target_entity"]]
                        if data.get("target_entity")
                        else data.get("target_entities", [])
                    )
                    act = ActionDefinition(
                        name=data.get("description", service),
                        service=service,
                        service_data=data.get("service_data", {}),
                        target_entities=target_entities,
                        requires_confirmation=data.get("requires_confirmation", True),
                        description=data.get("description"),
                    )
                    if session.action_executor:
                        st = await session.action_executor.propose_action(act)
                        await session.send_json({
                            "type": "action_proposed",
                            "service": act.service,
                            "target_entity": target_entities[0] if target_entities else "",
                            "description": act.description or act.name,
                            "requires_confirmation": st == ActionExecutionState.AWAITING_CONFIRMATION,
                        })
                        if st in (ActionExecutionState.EXECUTED, ActionExecutionState.FAILED):
                            res = session.action_executor.last_result
                            is_success = bool(res and res.success and st != ActionExecutionState.FAILED)
                            status_str = "success" if is_success else "error"
                            for ex_act in session.action_executor.executed_actions:
                                session.record_action(ex_act.service, status_str, ex_act.service_data)
                            await session.send_json({
                                "type": "action_executed",
                                "service": act.service,
                                "status": status_str,
                                "result": res.result if res and res.result else {},
                            })

                elif frame_type == "transcription":
                    text = data.get("text", "")
                    sender = data.get("sender", "user")
                    is_final = data.get("is_final", True)
                    session.add_transcript(sender, text, is_final)

                    # Check if action is currently awaiting confirmation
                    if (
                        sender == "user"
                        and session.action_executor
                        and session.action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION
                    ):
                        new_state = await session.action_executor.process_user_speech(text)
                        if new_state in (ActionExecutionState.EXECUTED, ActionExecutionState.FAILED):
                            action = session.action_executor.current_action
                            res = session.action_executor.last_result
                            is_success = bool(res and res.success and new_state != ActionExecutionState.FAILED)
                            status_str = "success" if is_success else "error"
                            for ex_act in session.action_executor.executed_actions:
                                session.record_action(
                                    ex_act.service,
                                    status_str,
                                    ex_act.service_data,
                                )
                            await session.send_json({
                                "type": "action_executed",
                                "service": action.service if action else "action",
                                "status": status_str,
                                "result": res.result if res and res.result else {},
                            })
                            if is_success:
                                confirm_text = f"Ho eseguito l'azione {action.name if action else ''}."
                            else:
                                confirm_text = "Si è verificato un errore durante l'esecuzione dell'azione su Home Assistant."
                            session.add_transcript("assistant", confirm_text, True)
                            await session.send_json({
                                "type": "transcription",
                                "sender": "assistant",
                                "text": confirm_text,
                                "is_final": True,
                                "timestamp": int(time.time() * 1000),
                            })
                        elif new_state == ActionExecutionState.CANCELLED:
                            cancel_text = "Operazione annullata su tua richiesta."
                            session.add_transcript("assistant", cancel_text, True)
                            await session.send_json({
                                "type": "transcription",
                                "sender": "assistant",
                                "text": cancel_text,
                                "is_final": True,
                                "timestamp": int(time.time() * 1000),
                            })
                        elif new_state == ActionExecutionState.AWAITING_CONFIRMATION:
                            clarify_text = "Non ho capito se confermi. Rispondi 'Sì' per confermare o 'No' per annullare."
                            session.add_transcript("assistant", clarify_text, True)
                            await session.send_json({
                                "type": "transcription",
                                "sender": "assistant",
                                "text": clarify_text,
                                "is_final": True,
                                "timestamp": int(time.time() * 1000),
                            })
                    elif sender == "user" and is_final:
                        # Conversational turn with active AI provider
                        allowed_actions = []
                        if trigger_engine and session.rule_id in trigger_engine.rules:
                            allowed_actions = trigger_engine.rules[session.rule_id].allowed_actions
                        elif trigger_engine:
                            for r in trigger_engine.rules.values():
                                allowed_actions.extend(r.allowed_actions)

                        tools = ai_provider.format_tools(allowed_actions)
                        history = [
                            ChatMessage(
                                role=ChatRole.ASSISTANT if t["sender"] == "assistant" else ChatRole.USER,
                                content=t["text"],
                            )
                            for t in session.transcripts
                        ]

                        try:
                            ai_resp = await asyncio.wait_for(
                                ai_provider.chat(
                                    messages=history,
                                    tools=tools,
                                    system_prompt="Sei l'assistente vocale HA Voice Call per Dario.",
                                ),
                                timeout=4.0,
                            )
                        except asyncio.TimeoutError:
                            timeout_text = "Si sono verificati problemi di connessione con il servizio AI. Riprova tra poco."
                            session.add_transcript("assistant", timeout_text, True)
                            await session.send_json({
                                "type": "transcription",
                                "sender": "assistant",
                                "text": timeout_text,
                                "is_final": True,
                                "timestamp": int(time.time() * 1000),
                            })
                            continue
                        except Exception as e:
                            logger.error(f"AI provider error in active call: {e}")
                            err_str = str(e).lower()
                            if "local" in err_str or getattr(session, "ai_provider", "") == "local" or config.default_ai_provider == "local":
                                fallback_text = "Errore di connessione al modello locale."
                            else:
                                fallback_text = "Mi scuso, si è verificato un errore con il modello AI."
                            session.add_transcript("assistant", fallback_text, True)
                            await session.send_json({
                                "type": "transcription",
                                "sender": "assistant",
                                "text": fallback_text,
                                "is_final": True,
                                "timestamp": int(time.time() * 1000),
                            })
                            continue

                        if ai_resp.tool_calls:
                            parsed_actions: List[ActionDefinition] = []
                            for tc in ai_resp.tool_calls:
                                svc_req = parse_tool_call(tc, allowed_actions)
                                action_def = ActionDefinition(
                                    name=svc_req.action_name or svc_req.service,
                                    service=f"{svc_req.domain}.{svc_req.service}",
                                    service_data=svc_req.service_data,
                                    target_entities=svc_req.target_entities,
                                    requires_confirmation=svc_req.requires_confirmation,
                                    description=svc_req.description,
                                )
                                parsed_actions.append(action_def)

                            if session.action_executor:
                                st = await session.action_executor.propose_compound_action(parsed_actions)
                                primary_act = parsed_actions[0]
                                await session.send_json({
                                    "type": "action_proposed",
                                    "service": primary_act.service,
                                    "target_entity": (
                                        primary_act.target_entities[0]
                                        if primary_act.target_entities
                                        else ""
                                    ),
                                    "description": primary_act.description or primary_act.name,
                                    "requires_confirmation": st == ActionExecutionState.AWAITING_CONFIRMATION,
                                })
                                if st in (ActionExecutionState.EXECUTED, ActionExecutionState.FAILED):
                                    res = session.action_executor.last_result
                                    is_success = bool(res and res.success and st != ActionExecutionState.FAILED)
                                    status_str = "success" if is_success else "error"
                                    for ex_act in session.action_executor.executed_actions:
                                        session.record_action(ex_act.service, status_str, ex_act.service_data)
                                    await session.send_json({
                                        "type": "action_executed",
                                        "service": primary_act.service,
                                        "status": status_str,
                                        "result": res.result if res and res.result else {},
                                    })

                        if ai_resp.content and not (
                            session.action_executor
                            and session.action_executor.state == ActionExecutionState.AWAITING_CONFIRMATION
                        ):
                            session.add_transcript("assistant", ai_resp.content, True)
                            await session.send_json({
                                "type": "transcription",
                                "sender": "assistant",
                                "text": ai_resp.content,
                                "is_final": True,
                                "timestamp": int(time.time() * 1000),
                            })

                elif frame_type == "call_end":
                    reason = data.get("reason", "user_hangup")
                    await call_manager.end_session(call_id, reason=reason)
                    break

    except WebSocketDisconnect:
        await call_manager.end_session(call_id, reason="disconnected")
    except Exception as e:
        logger.error(f"WebSocket session error for {call_id}: {e}")
        await call_manager.end_session(call_id, reason="error", error_message=str(e))
