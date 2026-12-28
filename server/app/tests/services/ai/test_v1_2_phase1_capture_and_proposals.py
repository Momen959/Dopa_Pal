"""Tests for SRS v1.4 Flow 1 (Capture to Task: FR-CAP-01..17, AC-CAP-01..08, NFR-PRIV-01)
and Flow 5 confirmation / expiry gates."""

from __future__ import annotations

import asyncio
import datetime
import logging
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.memory import PendingAgentAction, TaskDraft
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services.ai.agent import AgentRunner
from app.services.ai.agent_tools import tool_requires_confirmation
from app.services.ai.parsers.date_parser import parse_deadline
from app.services.ai.service import AIService, IngestOptions
from app.services.draft_service import create_draft


def _isolated_client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return SessionLocal, override_get_db


def _patch_app_lifespan():
    return (
        patch("app.main.Base.metadata.create_all"),
        patch("app.main.ws_manager.startup", new_callable=AsyncMock),
        patch("app.main.ws_manager.shutdown", new_callable=AsyncMock),
        patch("app.main._periodic_google_sync", new_callable=AsyncMock),
        patch("app.main._periodic_notion_sync", new_callable=AsyncMock),
        patch("app.main._periodic_jira_sync", new_callable=AsyncMock),
    )


def test_ac_cap_05_date_parser_table_17_english_and_arabic():
    """AC-CAP-05 (FR-CAP-08, 09, 10, 11): all 9 Table 17 forms in English and Arabic."""
    # Wednesday 2026-12-23 14:35:00
    wed = datetime.datetime(2026, 12, 23, 14, 35, 0)
    # Friday 2026-12-25 10:15:00
    fri = datetime.datetime(2026, 12, 25, 10, 15, 0)

    # 1. ISO date
    r_iso = parse_deadline("Submit tax form 2027-01-05", reference=wed)
    assert r_iso.deadline == datetime.datetime(2027, 1, 5, 14, 35, 0)
    assert r_iso.ambiguous is False

    # 2. Numeric slash day-first + ambiguity flag
    r_slash = parse_deadline("Pay rent 30/12", reference=wed)
    assert r_slash.deadline == datetime.datetime(2026, 12, 30, 14, 35, 0)
    assert r_slash.ambiguous is False

    r_ambig = parse_deadline("Dentist 5/1", reference=wed)
    assert r_ambig.deadline == datetime.datetime(2027, 1, 5, 14, 35, 0)
    assert r_ambig.ambiguous is True

    # 3 & 4. Bare tomorrow & "by tomorrow" + Arabic بكرة
    assert parse_deadline("Call dentist tomorrow", reference=wed).deadline == datetime.datetime(2026, 12, 24, 14, 35, 0)
    assert parse_deadline("Call dentist by tomorrow", reference=wed).deadline == datetime.datetime(2026, 12, 24, 14, 35, 0)
    assert parse_deadline("مراجعة المحاضرة بكرة", reference=wed).deadline == datetime.datetime(2026, 12, 24, 14, 35, 0)

    # 5. Friday when today IS Friday -> TODAY at capture time (EN & AR)
    assert parse_deadline("Finish report Friday", reference=fri).deadline == datetime.datetime(2026, 12, 25, 10, 15, 0)
    assert parse_deadline("تسليم التقرير يوم الجمعة", reference=fri).deadline == datetime.datetime(2026, 12, 25, 10, 15, 0)

    # 6. Friday when today is Wednesday -> coming Friday at capture time (not midnight!)
    assert parse_deadline("Finish report Friday", reference=wed).deadline == datetime.datetime(2026, 12, 25, 14, 35, 0)
    assert parse_deadline("تسليم المشروع يوم الجمعة", reference=wed).deadline == datetime.datetime(2026, 12, 25, 14, 35, 0)

    # 7. Friday at 5 -> coming Friday at 17:00 (EN & AR)
    assert parse_deadline("Demo Friday at 5", reference=wed).deadline == datetime.datetime(2026, 12, 25, 17, 0, 0)
    assert parse_deadline("تسليم المشروع يوم الجمعة الساعة 5", reference=wed).deadline == datetime.datetime(2026, 12, 25, 17, 0, 0)

    # 8. next week / الأسبوع الجاي -> +7 days at capture time
    assert parse_deadline("Review notes next week", reference=wed).deadline == datetime.datetime(2026, 12, 30, 14, 35, 0)
    assert parse_deadline("مراجعة الملاحظات الأسبوع الجاي", reference=wed).deadline == datetime.datetime(2026, 12, 30, 14, 35, 0)

    # 9. today / النهاردة + duration-only must NOT invent a date
    assert parse_deadline("Send invoice today", reference=wed).deadline == datetime.datetime(2026, 12, 23, 14, 35, 0)
    assert parse_deadline("ابعت الفاتورة النهاردة", reference=wed).deadline == datetime.datetime(2026, 12, 23, 14, 35, 0)
    assert parse_deadline("Buy groceries takes 30 minutes", reference=wed).deadline is None


def test_ac_cap_01_ten_casual_messages_never_create_task_or_draft():
    """AC-CAP-01 (FR-CAP-01, 16, 17): 10 messages (3 long, 2 with dates) -> 0 tasks, 0 drafts."""
    SessionLocal, _ = _isolated_client()
    db = SessionLocal()
    try:
        user = User(email="u@d.app", name="U", language="en", wake_time_pref=datetime.time(8, 0))
        db.add(user)
        db.commit()
        db.refresh(user)

        messages = [
            "Hey, how is my day looking?",
            "I still have to email the landlord about the deposit",
            "Honestly I slept poorly and my brain feels a bit foggy right now.",
            "The client mentioned we should probably ship the redesigned onboarding screens before 2027-01-05 if possible, though nobody confirmed yet.",
            "I have been thinking a lot about how to organize the research notes, collect all the citations, check the formatting, and double-check the graphs before the team meets.",
            "Remember when we talked about cleaning out the storage closet this weekend? I still haven't touched a single box in there and it's stressing me out.",
            "My dentist appointment is by tomorrow afternoon, hope traffic is light.",
            "Sometimes starting feels harder than the actual work itself.",
            "Thanks for listening, that helped.",
            "Just checking in before lunch.",
        ]
        assert len(messages) == 10

        runner = AgentRunner(ai_service=AIService(IngestOptions(use_llm=False)))
        for msg in messages:
            res = asyncio.run(runner.run([{"role": "user", "content": msg}], db=db, user=user))
            assert res.pending_drafts == []
            assert "create_task" not in res.tools_executed

        assert db.query(Task).count() == 0
        assert db.query(TaskDraft).count() == 0
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_casual_chat_blocks_llm_create_task_tool_call():
    """FR-CAP-01 / FR-CAP-17: even if a small LLM emits create_task on casual chat, it is blocked."""
    SessionLocal, _ = _isolated_client()
    db = SessionLocal()
    try:
        user = User(email="u2@d.app", name="U2", language="en", wake_time_pref=datetime.time(8, 0))
        db.add(user)
        db.commit()
        db.refresh(user)

        ai = AIService(IngestOptions(use_llm=True))
        mock_llm = MagicMock()
        mock_llm.chat_with_tools.return_value = {
            "content": "",
            "tool_calls": [
                {"id": "c_casual", "name": "create_task", "arguments": {"task_text": "Email the landlord about the deposit"}}
            ],
        }
        ai._llm_client = mock_llm

        runner = AgentRunner(ai_service=ai)
        res = asyncio.run(runner.run(
            [{"role": "user", "content": "I still have to email the landlord about the deposit"}],
            db=db,
            user=user,
        ))
        assert res.tools_executed == []
        assert res.pending_drafts == []
        assert db.query(Task).count() == 0
        assert db.query(TaskDraft).count() == 0
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_ac_cap_02_03_08_draft_gates_no_deadline_idempotent_confirm_and_discard():
    """AC-CAP-02, AC-CAP-03, AC-CAP-08 (FR-CAP-02..05, 14, 15)."""
    SessionLocal, _ = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_app_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                # AC-CAP-03: no-date & no-effort draft has NO +7d default and NO guessed effort
                r1 = client.post("/api/v1/drafts", json={"raw_text": "Email the landlord about the deposit"})
                assert r1.status_code == 200
                d1 = r1.json()["draft"]
                assert d1["deadline"] is None
                assert d1["needs_deadline"] is True
                assert len(d1["suggested_deadlines"]) >= 2
                assert d1["estimated_hours"] is None
                assert d1["needs_effort"] is True
                assert d1["energy_price"] is None
                assert client.get("/api/v1/tasks").json() == []

                # Confirm blocked without deadline
                r_blk = client.post(f"/api/v1/drafts/{d1['id']}/confirm")
                assert r_blk.status_code == 400
                assert client.get("/api/v1/tasks").json() == []

                # Edit deadline, energy_price, and oversized block (200m -> split <= 120m, FR-CAP-04/07)
                r_upd = client.patch(f"/api/v1/drafts/{d1['id']}", json={
                    "deadline": "2027-01-05",
                    "energy_price": 45.0,
                    "blocks": [{"title": "Draft email & gather receipts", "duration_minutes": 200}],
                })
                assert r_upd.status_code == 200
                d1_upd = r_upd.json()["draft"]
                assert d1_upd["deadline"].startswith("2027-01-05")
                assert d1_upd["deadline_display"] is not None
                assert d1_upd["energy_price"] == 45.0
                assert all(b["duration_minutes"] <= 120 and b["title"] for b in d1_upd["blocks"])
                assert sum(b["duration_minutes"] for b in d1_upd["blocks"]) == 200

                # AC-CAP-02: confirm twice -> exactly ONE task created
                c1 = client.post(f"/api/v1/drafts/{d1['id']}/confirm")
                c2 = client.post(f"/api/v1/drafts/{d1['id']}/confirm")
                assert c1.status_code == 200 and c2.status_code == 200
                assert c1.json()["task_id"] == c2.json()["task_id"]
                assert c2.json()["already_confirmed"] is True
                assert len(client.get("/api/v1/tasks").json()) == 1

                # AC-CAP-03 (no-deadline path): explicit "no deadline" stores task.deadline=None & bubble still works
                r_nodl = client.post("/api/v1/drafts", json={"raw_text": "Organize bookmarks takes 30 minutes"})
                d_nodl = r_nodl.json()["draft"]
                assert d_nodl["deadline"] is None and d_nodl["needs_deadline"] is True
                c_nodl = client.post(f"/api/v1/drafts/{d_nodl['id']}/confirm", json={"allow_no_deadline": True})
                assert c_nodl.status_code == 200
                tasks_now = client.get("/api/v1/tasks").json()
                nodl_task = [t for t in tasks_now if t["id"] == c_nodl.json()["task_id"]][0]
                assert nodl_task["deadline"] is None
                # GET /api/v1/bubble/next must handle deadline=None without crashing
                assert client.get("/api/v1/bubble/next").status_code == 200

                # AC-CAP-08: discard leaves 0 new tasks & 0 new blocks and shows status="discarded"
                db = SessionLocal()
                blocks_before = db.query(SubBlock).count()
                db.close()

                d2 = client.post("/api/v1/drafts", json={"raw_text": "Clean desk tomorrow takes 1 hour"}).json()["draft"]
                disc = client.post(f"/api/v1/drafts/{d2['id']}/discard")
                assert disc.status_code == 200 and disc.json()["draft"]["status"] == "discarded"
                assert client.post(f"/api/v1/drafts/{d2['id']}/confirm").status_code == 400
                assert len(client.get("/api/v1/tasks").json()) == 2
                db = SessionLocal()
                assert db.query(SubBlock).count() == blocks_before
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_cap_04_five_hour_draft_blocks_titled_and_capped_model_off_and_on():
    """AC-CAP-04 (FR-CAP-06, 07): 5h task drafted with model OFF and model ON -> titled & <= 120m."""
    SessionLocal, _ = _isolated_client()
    db = SessionLocal()
    try:
        user = User(email="cap04@d.app", name="C4", language="en", wake_time_pref=datetime.time(8, 0))
        db.add(user)
        db.commit()
        db.refresh(user)

        # Model OFF
        d_off = create_draft(
            db, user.id, "Write thesis literature review takes 5 hours tomorrow", source_type="assistant", llm_client=None
        )
        assert len(d_off.blocks_json) >= 3
        assert sum(b["duration_minutes"] for b in d_off.blocks_json) == 300
        assert all(bool(b.get("title") and str(b["title"]).strip()) for b in d_off.blocks_json)
        assert all(1 <= int(b["duration_minutes"]) <= 120 for b in d_off.blocks_json)

        # Model ON (even if LLM returns an untitled 210-min mega-block, cap & titles still hold)
        mock_llm = MagicMock()
        mock_llm.enrich_task.return_value = {
            "ai_sub_tasks": [
                {"title": "", "duration_minutes": 210},
                {"title": "Synthesize findings", "duration_minutes": 90},
            ]
        }
        d_on = create_draft(
            db, user.id, "Write thesis literature review takes 5 hours tomorrow", source_type="assistant", llm_client=mock_llm
        )
        assert mock_llm.enrich_task.called
        assert len(d_on.blocks_json) >= 3
        assert sum(b["duration_minutes"] for b in d_on.blocks_json) == 300
        assert all(bool(b.get("title") and str(b["title"]).strip()) for b in d_on.blocks_json)
        assert all(1 <= int(b["duration_minutes"]) <= 120 for b in d_on.blocks_json)
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_ac_cap_06_parse_confidence_persisted_and_orders_drafts():
    """AC-CAP-06 (FR-CAP-12, FR-SYN-12): parse_confidence is stored, readable, and orders items."""
    SessionLocal, _ = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_app_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                high = client.post("/api/v1/drafts", json={"raw_text": "Submit report 2027-01-05 takes 2 hours"}).json()["draft"]
                low = client.post("/api/v1/drafts", json={"raw_text": "Check notes later"}).json()["draft"]
                assert high["parse_confidence"] > low["parse_confidence"]

                listed = client.get("/api/v1/drafts?status=draft").json()["drafts"]
                by_id = {d["id"]: d for d in listed}
                assert by_id[high["id"]]["parse_confidence"] == high["parse_confidence"]
                ordered = sorted(listed, key=lambda d: d["parse_confidence"], reverse=True)
                assert ordered[0]["id"] == high["id"]
    finally:
        app.dependency_overrides.clear()


def test_ac_cap_07_and_fr_cap_16_zero_text_leaks_and_voice_draft_door(caplog, capsys):
    """AC-CAP-07 (FR-CAP-13, NFR-PRIV-01) & FR-CAP-16: unique canary never logged; voice enters draft flow."""
    canary = "CANARY_SECRET_PHRASE_991"
    SessionLocal, _ = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_app_lifespan()
        with p1, p2, p3, p4, p5, p6, \
             patch("app.api.v1.drafts.speech_to_text_service.audio_bytes_to_text_async", new_callable=AsyncMock, return_value=f"Call doctor {canary} tomorrow takes 30 minutes"), \
             caplog.at_level(logging.DEBUG):
            with make_authenticated_client(app, SessionLocal) as client:
                # 1. Text draft capture
                r_txt = client.post("/api/v1/drafts", json={"raw_text": f"Write memo {canary} tomorrow takes 1 hour"})
                assert r_txt.status_code == 200

                # 2. Voice draft capture (FR-CAP-16) — creates draft, NOT task
                r_voice = client.post(
                    "/api/v1/drafts/voice",
                    files={"file": ("memo.webm", b"RIFF0000WAVEfakebytes", "audio/webm")},
                    data={"source_type": "voice"},
                )
                assert r_voice.status_code == 200
                assert r_voice.json()["draft"]["source_type"] == "voice"
                assert client.get("/api/v1/tasks").json() == []

                # 3. Legacy ingest route (still must never leak raw text!)
                r_ing = client.post("/api/v1/tasks/ingest", json={"source_text": f"Legacy {canary} tomorrow", "source_type": "highlight"})
                assert r_ing.status_code == 201

            captured = capsys.readouterr()
            combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
            assert canary not in combined_logs
            assert canary not in captured.out
            assert canary not in captured.err
    finally:
        app.dependency_overrides.clear()


def test_all_structural_tools_require_confirmation_and_expired_proposals_block():
    for tool_name, args in (
        ("edit_task", {"task_id": 1, "title": "X"}),
        ("edit_sub_block", {"sub_block_id": 1, "action": "complete"}),
        ("complete_task", {"task_id": 1}),
        ("delete_task", {"task_id": 1}),
        ("reschedule_day", {}),
        ("segment_task", {"task_id": 1, "apply_to_task": True}),
        ("create_external_task", {"provider": "notion", "title": "X"}),
        ("update_external_task", {"provider": "jira", "external_id": "DOP-1"}),
    ):
        assert tool_requires_confirmation(tool_name, args) is True

    # Read / preview-only stay immediate
    assert tool_requires_confirmation("query_tasks", {}) is False
    assert tool_requires_confirmation("segment_task", {"raw_text": "X", "apply_to_task": False}) is False

    SessionLocal, _ = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_app_lifespan()
        with p1, p2, p3, p4, p5, p6:
            db = SessionLocal()
            user = User(email="exp@d.app", name="E", language="en", wake_time_pref=datetime.time(8, 0))
            db.add(user)
            db.commit()
            db.refresh(user)
            exp_user_id = user.id
            expired_act = PendingAgentAction(
                id="expired-1",
                user_id=exp_user_id,
                tool_name="reschedule_day",
                summary="Old reflow",
                arguments_json={},
                status="pending",
                expires_at=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(hours=1),
            )
            db.add(expired_act)
            db.commit()
            db.close()

            with make_authenticated_client(app, SessionLocal, user_id=exp_user_id) as client:

                pending = client.get("/api/v1/chat/actions/pending").json()["actions"]
                assert pending == []
                conf = client.post("/api/v1/chat/actions/expired-1/confirm").json()
                assert conf["action"]["status"] == "expired"
    finally:
        app.dependency_overrides.clear()
