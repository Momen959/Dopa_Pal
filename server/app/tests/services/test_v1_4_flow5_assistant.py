"""Tests for SRS v1.4 Flow 5 (The In-App Assistant: FR-AST-01..09, AC-AST-01..05) and non-null account_id scoping."""

from __future__ import annotations

import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.assistant import AssistantConversation, AssistantProposal
from app.models.memory import TaskDraft
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import assistant_proposal_service
from app.services.ai.agent_tools import (
    CONFIRMATION_REQUIRED_TOOLS,
    READ_ONLY_TOOLS,
    tool_requires_confirmation,
)
from app.services.ai.service import AIService, IngestOptions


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
    return SessionLocal


def _patch_lifespan():
    return (
        patch("app.main.Base.metadata.create_all"),
        patch("app.main.ws_manager.startup", new_callable=AsyncMock),
        patch("app.main.ws_manager.shutdown", new_callable=AsyncMock),
        patch("app.main._periodic_interrupt_evaluation", new_callable=AsyncMock),
        patch("app.main._periodic_google_sync", new_callable=AsyncMock),
        patch("app.main._periodic_notion_sync", new_callable=AsyncMock),
        patch("app.main._periodic_jira_sync", new_callable=AsyncMock),
    )


def _seed_task(db, user_id: int, title: str, hours: float = 2.0, days_ahead: int = 3) -> Task:
    now = datetime.datetime.now().replace(microsecond=0)
    t = Task(
        user_id=user_id,
        title=title,
        raw_source_text=title,
        source_type="manual",
        deadline=now + datetime.timedelta(days=days_ahead),
        estimated_hours=hours,
        energy_price=int(round(hours * 12)),
        intensity_class="moderate",
        status="pending",
        pinch_score=60.0,
    )
    db.add(t)
    db.flush()
    db.add(SubBlock(
        task_id=t.id,
        sequence=1,
        title=f"{title} — Initial block",
        duration_minutes=min(120, max(15, int(hours * 60))),
        scheduled_date=datetime.date.today(),
        status="pending",
    ))
    db.commit()
    db.refresh(t)
    return t


def test_fr_ast_05_and_ac_ast_03_every_read_tool_answers_without_permission_and_remember_makes_draft():
    """FR-AST-04, FR-AST-05, AC-AST-03: every read tool needs zero permission and changes nothing;
    every structural mutation requires confirmation; 'remember to ...' creates a draft and 0 tasks."""
    # Exhaustive read-only tool check
    expected_reads = {
        "query_tasks",
        "query_day_status",
        "list_connected_services",
        "query_external_items",
        "list_pending_proposals",
    }
    assert READ_ONLY_TOOLS == expected_reads
    for name in READ_ONLY_TOOLS:
        assert tool_requires_confirmation(name, {}) is False
    # Preview-only segmentation changes nothing
    assert tool_requires_confirmation("segment_task", {"raw_text": "Write essay", "apply_to_task": False}) is False
    # Applying a split MUST propose
    assert tool_requires_confirmation("segment_task", {"task_id": 1, "apply_to_task": True}) is True
    # Every structural mutation requires confirmation
    for mut in (
        "edit_task", "edit_sub_block", "complete_task", "delete_task",
        "reschedule_day", "merge_tasks", "move_task", "propose_changes",
        "create_external_task", "update_external_task",
    ):
        assert mut in CONFIRMATION_REQUIRED_TOOLS
        assert tool_requires_confirmation(mut, {}) is True

    # End-to-end AC-AST-03 via /api/v1/chat (deterministic mode, no LLM needed per UC-AST-01 A3)
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="ast3@d.app", name="A3", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            _seed_task(db, user.id, "Finish compiler lab", hours=2.0, days_ahead=2)
            db.close()

            offline_ai = AIService(IngestOptions(use_llm=False))
            with make_authenticated_client(app, SessionLocal) as client, patch("app.api.v1.chat.get_ai_service", return_value=offline_ai):
                # 1. Read question: "what's left today?" -> answers immediately, 0 proposals, 0 writes
                r_read = client.post("/api/v1/chat", json={"messages": [{"role": "user", "content": "what's left today?"}]})
                assert r_read.status_code == 200
                body_r = r_read.json()
                assert body_r["pending_actions"] == []
                assert body_r["pending_drafts"] == []
                assert "query_day_status" in body_r["tools_executed"]
                assert "Finish compiler lab" in body_r["reply"]
                assert "energy" in body_r["reply"].lower()

                # 2. Capture request: "remember to call the dentist tomorrow" -> draft only, 0 new tasks
                r_cap = client.post(
                    "/api/v1/chat",
                    json={"messages": [{"role": "user", "content": "remember to call the dentist tomorrow"}]},
                )
                assert r_cap.status_code == 200
                body_c = r_cap.json()
                assert len(body_c["pending_drafts"]) == 1
                assert "dentist" in body_c["pending_drafts"][0]["title"].lower()

                db = SessionLocal()
                assert db.query(Task).count() == 1  # Still only the original task!
                assert db.query(TaskDraft).filter(TaskDraft.status == "draft").count() == 1
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_ast_01_split_proposal_lists_blocks_unchanged_until_accept_then_applies_atomically():
    """AC-AST-01 (FR-AST-01, 02, 03, 07): 'this is too big' proposes split blocks + 1-sentence rationale;
    task is unchanged until accepted; accepting creates every block at once."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="ast1@d.app", name="A1", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            task = _seed_task(db, user.id, "Write thesis methodology chapter", hours=4.0, days_ahead=4)
            tid = task.id
            orig_block_ids = [sb.id for sb in task.sub_blocks]
            db.close()

            offline_ai = AIService(IngestOptions(use_llm=False))
            with make_authenticated_client(app, SessionLocal) as client, patch("app.api.v1.chat.get_ai_service", return_value=offline_ai):
                r_split = client.post(
                    "/api/v1/chat",
                    json={"messages": [{"role": "user", "content": "this is too big"}]},
                )
                assert r_split.status_code == 200
                props = r_split.json()["pending_actions"]
                assert len(props) == 1
                prop = props[0]
                assert prop["state"] == "pending"
                assert prop["reason"]  # FR-AST-07 1-sentence split rationale
                proposed_blocks = prop["changes"][0]["proposed_blocks"]
                assert len(proposed_blocks) >= 2
                assert all(b["title"] and 5 <= b["duration_minutes"] <= 120 for b in proposed_blocks)

                # Task MUST be untouched before confirmation
                db = SessionLocal()
                t_before = db.query(Task).filter(Task.id == tid).first()
                assert [sb.id for sb in t_before.sub_blocks] == orig_block_ids
                db.close()

                # Accept proposal atomically
                r_acc = client.post(f"/api/v1/assistant/proposals/{prop['proposal_id']}/accept")
                assert r_acc.status_code == 200
                assert r_acc.json()["proposal"]["state"] == "accepted"
                assert r_acc.json()["applied_count"] == 1

                db = SessionLocal()
                t_after = db.query(Task).filter(Task.id == tid).first()
                assert len(t_after.sub_blocks) == len(proposed_blocks)
                assert [sb.title for sb in sorted(t_after.sub_blocks, key=lambda b: b.sequence)] == [
                    b["title"] for b in proposed_blocks
                ]
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_ast_02_three_task_atomic_proposal_rolls_back_zero_of_three_when_one_deleted():
    """AC-AST-02 (FR-AST-02, FR-AST-03): 3-task proposal accepted after 1 of the 3 tasks is deleted
    elsewhere -> 0 of 3 applied, full rollback inside same transaction, stated failure reason."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="ast2@d.app", name="A2", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            t1 = _seed_task(db, user.id, "Task Alpha Original", hours=1.0, days_ahead=3)
            t2 = _seed_task(db, user.id, "Task Beta Original", hours=2.0, days_ahead=4)
            t3 = _seed_task(db, user.id, "Task Gamma Original", hours=1.5, days_ahead=5)
            id1, id2, id3 = t1.id, t2.id, t3.id
            db.close()

            with make_authenticated_client(app, SessionLocal) as client:
                # Build ONE atomic proposal covering all 3 tasks (edit #1, complete #2, edit #3)
                r_create = client.post("/api/v1/assistant/proposals", json={
                    "summary": "Update Alpha, complete Beta, and rename Gamma",
                    "items": [
                        {"kind": "edit_task", "arguments": {"task_id": id1, "title": "Task Alpha CHANGED"}},
                        {"kind": "complete", "arguments": {"task_id": id2}},
                        {"kind": "edit_task", "arguments": {"task_id": id3, "title": "Task Gamma CHANGED"}},
                    ],
                })
                assert r_create.status_code == 200
                prop = r_create.json()["proposal"]
                assert set(prop["affected_task_ids"]) == {id1, id2, id3}

                # Delete Task Beta in a separate session (simulating another window!) BEFORE accept
                db2 = SessionLocal()
                victim = db2.query(Task).filter(Task.id == id2).first()
                db2.delete(victim)
                db2.commit()
                count_before_accept = db2.query(Task).count()
                assert count_before_accept == 2
                db2.close()

                # Attempt to accept the 3-item proposal -> MUST fail cleanly with 0 of 3 applied!
                r_acc = client.post(f"/api/v1/assistant/proposals/{prop['proposal_id']}/accept")
                assert r_acc.status_code == 409
                detail = r_acc.json()["detail"]
                assert detail["applied"] is False
                assert detail["applied_count"] == 0
                assert f"#{id2}" in detail["error"] or "Task Beta Original" in detail["error"]

                # Prove ZERO of 3 applied: Alpha & Gamma MUST still hold their original titles & pending status!
                db3 = SessionLocal()
                assert db3.query(Task).count() == count_before_accept == 2
                a_after = db3.query(Task).filter(Task.id == id1).first()
                g_after = db3.query(Task).filter(Task.id == id3).first()
                assert a_after.title == "Task Alpha Original" and a_after.status == "pending"
                assert g_after.title == "Task Gamma Original" and g_after.status == "pending"
                db3.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_ast_04_expired_proposal_refused_server_side_at_accept_and_excluded_from_inbox():
    """AC-AST-04 (FR-AST-06, UC-AST-04): proposal past expires_at is refused server-side directly
    on accept (without calling inbox first!), marked expired, and absent from waiting inbox."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="ast4@d.app", name="A4", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            t = _seed_task(db, user.id, "Expiring proposal task", hours=2.0, days_ahead=3)
            tid = t.id
            db.close()

            with make_authenticated_client(app, SessionLocal) as client:
                r_p = client.post("/api/v1/assistant/proposals", json={
                    "items": [{"kind": "edit_task", "arguments": {"task_id": tid, "title": "Should Never Apply"}}],
                })
                assert r_p.status_code == 200
                pid = r_p.json()["proposal"]["proposal_id"]

                # Backdate expires_at directly in DB without calling GET /proposals (window sat open!)
                db = SessionLocal()
                row = db.query(AssistantProposal).filter(AssistantProposal.proposal_id == pid).first()
                row.expires_at = assistant_proposal_service.utcnow_naive() - datetime.timedelta(hours=2)
                db.commit()
                db.close()

                # Trap 2: accept directly -> server enforces expiry and returns HTTP 410!
                r_acc = client.post(f"/api/v1/assistant/proposals/{pid}/accept")
                assert r_acc.status_code == 410
                detail = r_acc.json()["detail"]
                assert detail["applied_count"] == 0
                assert detail["proposal"]["state"] == "expired"

                # Task untouched
                db = SessionLocal()
                assert db.query(Task).filter(Task.id == tid).first().title == "Expiring proposal task"
                db.close()

                # Waiting inbox excludes expired proposal; history keeps it readable
                inbox = client.get("/api/v1/assistant/proposals?include_history=true").json()
                assert inbox["count"] == 0
                assert inbox["proposals"] == []
                assert any(h["proposal_id"] == pid and h["state"] == "expired" for h in inbox["history"])
    finally:
        app.dependency_overrides.clear()


def test_ac_ast_05_split_rationale_grounded_in_data_and_edit_re_presents_before_applying():
    """AC-AST-05 (FR-AST-07, FR-AST-08, UC-AST-03): split rationale validates/composes from stored
    deadline, estimate, and block length; editing invalid date refuses; valid edit creates NEW pending
    proposal without applying until accepted."""
    dl = datetime.datetime(2026, 12, 31, 17, 0)

    # Trap 3: hallucinated model numbers MUST be rejected and replaced deterministically
    hallucinated = "Splits this 9 h task into 30 min blocks before 15 Jan 2027."
    reason, validated = assistant_proposal_service.build_or_validate_split_reason(
        estimated_hours=4.0,
        deadline=dl,
        block_length_minutes=60,
        block_count=4,
        candidate_reason=hallucinated,
    )
    assert validated is False
    assert "4 h" in reason and "60 min" in reason and "31 Dec 2026" in reason
    assert "9" not in reason and "30" not in reason

    # Accurate 1-sentence prose grounded in stored numbers is accepted
    accurate = "Splits this 4 h task into 4 blocks of 60 min to finish before the 31 Dec 2026 deadline."
    reason_ok, validated_ok = assistant_proposal_service.build_or_validate_split_reason(
        estimated_hours=4.0,
        deadline=dl,
        block_length_minutes=60,
        block_count=4,
        candidate_reason=accurate,
    )
    assert validated_ok is True and reason_ok == accurate

    # End-to-end edit-and-re-present flow
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="ast5@d.app", name="A5", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            t = _seed_task(db, user.id, "Build compiler optimizer", hours=4.0, days_ahead=3)
            tid = t.id
            t_dl_date = t.deadline.date()
            orig_block_count = len(t.sub_blocks)
            db.close()

            with make_authenticated_client(app, SessionLocal) as client:
                r_p = client.post("/api/v1/assistant/proposals", json={
                    "items": [{"kind": "split", "arguments": {"task_id": tid, "block_length_minutes": 60}}],
                })
                assert r_p.status_code == 200
                p_old = r_p.json()["proposal"]
                assert p_old["reason"] and "4 h" in p_old["reason"] and "60 min" in p_old["reason"]

                # UC-AST-03 A2: editing a block past the deadline refuses with 422 (no silent correction!)
                after_dl = (t_dl_date + datetime.timedelta(days=5)).isoformat()
                r_bad = client.post(f"/api/v1/assistant/proposals/{p_old['proposal_id']}/edit", json={
                    "item_index": 0,
                    "blocks": [{"title": "Late block", "duration_minutes": 60, "scheduled_date": after_dl}],
                })
                assert r_bad.status_code == 422

                # Valid edit -> creates BRAND-NEW pending proposal with diff notes; task STILL unchanged!
                today_iso = datetime.date.today().isoformat()
                edited_blocks = [
                    {"title": "Design IR passes", "duration_minutes": 45, "scheduled_date": today_iso},
                    {"title": "Implement constant folding", "duration_minutes": 45, "scheduled_date": today_iso},
                    {"title": "Benchmark optimization suite", "duration_minutes": 60, "scheduled_date": t_dl_date.isoformat()},
                ]
                r_ed = client.post(f"/api/v1/assistant/proposals/{p_old['proposal_id']}/edit", json={
                    "item_index": 0,
                    "blocks": edited_blocks,
                })
                assert r_ed.status_code == 200
                p_new = r_ed.json()["proposal"]
                assert p_new["proposal_id"] != p_old["proposal_id"]
                assert p_new["parent_proposal_id"] == p_old["proposal_id"]
                assert p_new["state"] == "pending"
                assert len(p_new["edit_diff"]) >= 1
                assert "2.5 h" in p_new["reason"]  # Recomputed from edited blocks (150m = 2.5 h)!

                # Editing MUST NOT apply anything to the task yet
                db = SessionLocal()
                assert len(db.query(Task).filter(Task.id == tid).first().sub_blocks) == orig_block_count
                old_row = db.query(AssistantProposal).filter(AssistantProposal.proposal_id == p_old["proposal_id"]).first()
                assert old_row.state == "cancelled"
                db.close()

                # Accepting the NEW edited proposal applies the exact 3 edited blocks!
                r_acc = client.post(f"/api/v1/assistant/proposals/{p_new['proposal_id']}/accept")
                assert r_acc.status_code == 200
                db = SessionLocal()
                t_after = db.query(Task).filter(Task.id == tid).first()
                assert [sb.title for sb in sorted(t_after.sub_blocks, key=lambda b: b.sequence)] == [
                    "Design IR passes",
                    "Implement constant folding",
                    "Benchmark optimization suite",
                ]
                assert t_after.estimated_hours == 2.5
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_fr_ast_01_merge_tasks_proposal_and_atomic_apply():
    """FR-AST-01: merge proposal combines 2 tasks' blocks & hours atomically on accept; reason is None on merge."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="astm@d.app", name="AM", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            t1 = _seed_task(db, user.id, "Draft API spec", hours=1.5, days_ahead=4)
            t2 = _seed_task(db, user.id, "Write OpenAPI examples", hours=1.0, days_ahead=2)
            id1, id2 = t1.id, t2.id
            db.close()

            with make_authenticated_client(app, SessionLocal) as client:
                r_m = client.post("/api/v1/assistant/proposals", json={
                    "items": [{
                        "kind": "merge",
                        "arguments": {"source_task_ids": [id1, id2], "merged_title": "Complete API Specification"},
                    }],
                })
                assert r_m.status_code == 200
                prop = r_m.json()["proposal"]
                assert prop["reason"] is None  # Class Diagram §10: reason lives ONLY on Split!
                assert set(prop["affected_task_ids"]) == {id1, id2}

                # Both tasks still separate before accept
                db = SessionLocal()
                assert db.query(Task).count() == 2
                db.close()

                r_acc = client.post(f"/api/v1/assistant/proposals/{prop['proposal_id']}/accept")
                assert r_acc.status_code == 200

                db = SessionLocal()
                remaining = db.query(Task).all()
                assert len(remaining) == 1
                assert remaining[0].id == id1
                assert remaining[0].title == "Complete API Specification"
                assert remaining[0].estimated_hours == 2.5
                assert len(remaining[0].sub_blocks) == 2  # Blocks from both merged tasks preserved!
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_fr_ast_09_account_isolation_and_db_state_check_constraint():
    """FR-AST-09 & FR-ACC-01: cross-account proposals are refused; DB CHECK rejects invalid state."""
    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        u1 = User(email="f5a@d.app", name="A", language="en", wake_time_pref=datetime.time(7, 30))
        u2 = User(email="f5b@d.app", name="B", language="en", wake_time_pref=datetime.time(7, 30))
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)

        t1 = _seed_task(db, u1.id, "Account 1 private task", hours=2.0)

        # Account 2 cannot propose a change touching Account 1's task (FR-AST-09 / UC-AST-02 A4)
        with pytest.raises(assistant_proposal_service.ProposalScopeError):
            assistant_proposal_service.create_proposal(
                db,
                account_id=u2.id,
                tool_name="edit_task",
                items_spec=[{"kind": "edit_task", "arguments": {"task_id": t1.id, "title": "Hijacked"}}],
            )

        prop1 = assistant_proposal_service.create_proposal(
            db,
            account_id=u1.id,
            tool_name="edit_task",
            items_spec=[{"kind": "edit_task", "arguments": {"task_id": t1.id, "title": "Account 1 rename"}}],
        )

        # Account 2's inbox does not see Account 1's proposal
        assert assistant_proposal_service.list_pending_proposals(db, u2.id)["count"] == 0
        # Account 2 cannot edit or cancel Account 1's proposal
        new_p, err, code = assistant_proposal_service.edit_proposal(db, u2.id, prop1.proposal_id, arguments={"title": "X"})
        assert new_p is None and code == 404
        c_p, c_err, c_code = assistant_proposal_service.cancel_proposal(db, u2.id, prop1.proposal_id)
        assert c_p is None and c_code == 404

        # DB CHECK constraint rejects invalid state
        db.add(AssistantProposal(
            proposal_id="bad-state-test",
            account_id=u1.id,
            tool_name="edit_task",
            summary="Bad state",
            changes={"items": []},
            expires_at=assistant_proposal_service.utcnow_naive() + datetime.timedelta(hours=1),
            state="half_applied",
        ))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        for model in (AssistantConversation, AssistantProposal):
            for row in db.query(model).all():
                assert row.account_id is not None
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_deterministic_intent_check_is_model_agnostic():
    """Explicit create/day-status intent routing runs identically regardless of which LLM is loaded."""
    import asyncio
    from unittest.mock import MagicMock
    from app.services.ai.agent import AgentRunner
    from app.services.ai.llm.nvidia_client import NvidiaConfig

    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        user = User(email="agn@d.app", name="Agn", language="en", wake_time_pref=datetime.time(7, 30))
        db.add(user)
        db.commit()
        db.refresh(user)

        for cfg in (
            NvidiaConfig(api_key="nv-cloud", base_url="https://integrate.api.nvidia.com/v1", model="meta/llama-3.3-70b-instruct"),
            NvidiaConfig(api_key="ollama", base_url="http://localhost:11434/v1", model="qwen2.5:0.5b-instruct"),
        ):
            # Case A: model mistakenly emits query_day_status on explicit remember-to-create utterance
            ai = AIService(IngestOptions(use_llm=True))
            mock_llm = MagicMock()
            mock_llm._config = cfg
            mock_llm.chat_with_tools.side_effect = [
                {"content": "", "tool_calls": [{"id": "c1", "name": "query_day_status", "arguments": {}}]},
                {"content": "Draft ready.", "tool_calls": []},
            ]
            ai._llm_client = mock_llm
            runner = AgentRunner(ai_service=ai)
            res = asyncio.run(runner.run(
                [{"role": "user", "content": "remember to call the dentist tomorrow"}],
                db=db,
                user=user,
            ))
            assert res.tools_executed == ["create_task"], f"Failed model-agnostic swap for {cfg.model}"
            assert len(res.pending_drafts) == 1
            assert db.query(Task).count() == 0

            # Case B: model emits plain prose with zero tool calls on explicit remember-to-create utterance
            ai2 = AIService(IngestOptions(use_llm=True))
            mock_llm2 = MagicMock()
            mock_llm2._config = cfg
            mock_llm2.chat_with_tools.side_effect = [
                {"content": "Sure, I can remind you about calling the dentist tomorrow.", "tool_calls": []},
            ]
            ai2._llm_client = mock_llm2
            runner2 = AgentRunner(ai_service=ai2)
            res2 = asyncio.run(runner2.run(
                [{"role": "user", "content": "remember to call the dentist tomorrow"}],
                db=db,
                user=user,
            ))
            assert res2.tools_executed == ["create_task"], f"Failed model-agnostic prose fallback for {cfg.model}"
            assert len(res2.pending_drafts) == 1
            assert db.query(Task).count() == 0
    finally:
        db.close()
        app.dependency_overrides.clear()
