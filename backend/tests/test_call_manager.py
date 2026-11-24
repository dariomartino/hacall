"""Unit tests for Call Session and Call Manager."""

import pytest
from src.call_manager import CallManager
from src.models import CallStatus, Priority


@pytest.mark.asyncio
async def test_create_session(call_manager: CallManager):
    session = await call_manager.create_session(
        rule_id="r1",
        rule_name="Test Rule",
        priority=Priority.HIGH,
        initial_prompt="Ciao Dario",
    )
    assert session.call_id is not None
    assert session.status == CallStatus.TRIGGERED
    assert session.rule_name == "Test Rule"
    assert session.initial_prompt == "Ciao Dario"
    assert call_manager.get_session(session.call_id) is not None


@pytest.mark.asyncio
async def test_transcript_accumulation(call_manager: CallManager):
    session = await call_manager.create_session()
    t1 = session.add_transcript("assistant", "Buongiorno!")
    t2 = session.add_transcript("user", "Ciao, spegni le luci.")

    assert len(session.transcripts) == 2
    assert session.transcripts[0]["text"] == "Buongiorno!"
    assert session.transcripts[1]["sender"] == "user"
    assert t1["timestamp"] > 0
    assert t2["timestamp"] >= t1["timestamp"]


@pytest.mark.asyncio
async def test_action_recording(call_manager: CallManager):
    session = await call_manager.create_session()
    session.record_action("climate.turn_off", "success", {"status": "ok"})

    assert len(session.actions_executed) == 1
    assert session.actions_executed[0]["service"] == "climate.turn_off"
    assert session.actions_executed[0]["status"] == "success"


@pytest.mark.asyncio
async def test_end_session_user_hangup(call_manager: CallManager):
    session = await call_manager.create_session(rule_id="r1")
    cid = session.call_id

    record = await call_manager.end_session(cid, reason="user_hangup")
    assert record is not None
    assert record.call_id == cid
    assert record.status == CallStatus.COMPLETED
    assert call_manager.get_session(cid) is None
    assert len(call_manager.get_history()) == 1


@pytest.mark.asyncio
async def test_end_session_error(call_manager: CallManager):
    session = await call_manager.create_session()
    cid = session.call_id

    record = await call_manager.end_session(cid, reason="error", error_message="WS dropped")
    assert record.status == CallStatus.FAILED
    assert record.error_message == "WS dropped"


@pytest.mark.asyncio
async def test_history_ordering_and_pagination(call_manager: CallManager):
    s1 = await call_manager.create_session(rule_name="Call 1")
    await call_manager.end_session(s1.call_id)

    s2 = await call_manager.create_session(rule_name="Call 2")
    await call_manager.end_session(s2.call_id)

    s3 = await call_manager.create_session(rule_name="Call 3")
    await call_manager.end_session(s3.call_id)

    # Most recent first
    hist = call_manager.get_history(limit=2, offset=0)
    assert len(hist) == 2
    assert hist[0].rule_name == "Call 3"
    assert hist[1].rule_name == "Call 2"

    hist_offset = call_manager.get_history(limit=2, offset=2)
    assert len(hist_offset) == 1
    assert hist_offset[0].rule_name == "Call 1"


@pytest.mark.asyncio
async def test_concurrent_sessions(call_manager: CallManager):
    s1 = await call_manager.create_session(call_id="c1")
    s2 = await call_manager.create_session(call_id="c2")

    active = call_manager.get_active_sessions()
    assert len(active) == 2

    await call_manager.end_session("c1")
    assert len(call_manager.get_active_sessions()) == 1
    assert call_manager.get_session("c2") is not None
