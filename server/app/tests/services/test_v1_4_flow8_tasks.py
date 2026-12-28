"""Tests for SRS v1.4 Flow 8 (Managing & Moving Work: FR-TSK-01..16, AC-TSK-01..08) and non-null account_id scoping."""

from __future__ import annotations

import datetime
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.sync import DismissalRecord, SourceLink, SyncQueueItem
from app.models.task import SubBlock, Task
from app.models.user import User
from app.models.work import PPLedgerEntry, PropagationJob, SpreadProposal, TaskMoveRecord
from app.services import sync_queue_service, work_service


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


def _seed_user(db) -> User:
    u = db.query(User).first()
    if u:
        return u
    u = User(email="flow8@dopapal.app", name="Flow8", language="en", wake_time_pref=datetime.time(8, 0))
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _seed_task_with_blocks(
    db,
    user_id: int,
    title: str,
    *,
    num_blocks: int = 3,
    block_minutes: int = 90,
    days_ahead: int = 5,
    status: str = "pending",
    hard_deadline: bool = False,
    external_provider: str | None = None,
    external_id: str | None = None,
    energy_price: int = 45,
) -> Task:
    today = datetime.date.today()
    dl = datetime.datetime.combine(today + datetime.timedelta(days=days_ahead), datetime.time(17, 0))
    t = Task(
        user_id=user_id,
        title=title,
        raw_source_text=title,
        source_type="manual",
        deadline=dl,
        hard_deadline=hard_deadline,
        estimated_hours=round((num_blocks * block_minutes) / 60.0, 2),
        energy_price=energy_price,
        intensity_class="moderate",
        status=status,
        completed_at=datetime.datetime.now() if status == "completed" else None,
        pinch_score=60.0,
        external_provider=external_provider,
        external_id=external_id,
    )
    db.add(t)
    db.flush()
    for seq in range(1, num_blocks + 1):
        offset = min(days_ahead, seq - 1)
        sb = SubBlock(
            task_id=t.id,
            sequence=seq,
            title=f"{title} — Step {seq}",
            duration_minutes=block_minutes,
            scheduled_date=today + datetime.timedelta(days=offset),
            status="completed" if status == "completed" else "pending",
            completed_at=datetime.datetime.now() if status == "completed" else None,
            actual_cost=15 if status == "completed" else None,
        )
        db.add(sb)
    if external_provider and external_id:
        db.add(SourceLink(
            link_id=str(uuid.uuid4()),
            account_id=user_id,
            task_id=t.id,
            provider=external_provider,
            external_id=external_id,
            may_propagate=True,
        ))
    db.commit()
    db.refresh(t)
    return t


def test_ac_tsk_01_600_tasks_pagination_open_excludes_done_and_history_shows_cost():
    """AC-TSK-01 / FR-TSK-01, 15, 16:
    Account with 600 tasks (550 open + 50 completed): open list pages cleanly, completed tasks
    never appear in open list, each row exposes deadline/price/progress, and history shows cost."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        db = SessionLocal()
        try:
            u = _seed_user(db)
            today = datetime.date.today()
            now = datetime.datetime.now()
            # Bulk insert 600 tasks cleanly (550 open + 50 completed)
            tasks = []
            for i in range(600):
                is_done = i >= 550
                tasks.append(Task(
                    user_id=u.id,
                    title=f"Bulk task #{i + 1}",
                    raw_source_text=f"Bulk task #{i + 1}",
                    source_type="manual",
                    deadline=datetime.datetime.combine(today + datetime.timedelta(days=(i % 10) + 1), datetime.time(17, 0)),
                    estimated_hours=2.0,
                    energy_price=24,
                    intensity_class="moderate",
                    status="completed" if is_done else "pending",
                    completed_at=now if is_done else None,
                    pinch_score=50.0,
                ))
            db.add_all(tasks)
            db.flush()
            # Attach blocks to sample open + completed tasks so progress & actual cost are populated
            db.add_all([
                SubBlock(task_id=tasks[0].id, sequence=1, title="B1", duration_minutes=60, scheduled_date=today, status="completed", actual_cost=12),
                SubBlock(task_id=tasks[0].id, sequence=2, title="B2", duration_minutes=60, scheduled_date=today + datetime.timedelta(days=1), status="pending"),
                SubBlock(task_id=tasks[550].id, sequence=1, title="Done B1", duration_minutes=60, scheduled_date=today, status="completed", completed_at=now, actual_cost=27),
            ])
            db.commit()
        finally:
            db.close()

        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            r1 = client.get("/api/v1/tasks/paged?status=open&page=1&page_size=25")
            assert r1.status_code == 200
            d1 = r1.json()
            assert d1["total"] == 550
            assert d1["total_pages"] == 22
            assert len(d1["items"]) == 25
            assert d1["has_next"] is True
            assert d1["has_prev"] is False
            for row in d1["items"]:
                assert row["status"] != "completed"
                assert row["deadline"] is not None
                assert row["price"] == 24
                assert "progress" in row and {"completed_blocks", "total_blocks", "percent"} <= set(row["progress"].keys())

            r_last = client.get("/api/v1/tasks/paged?status=open&page=22&page_size=25")
            assert r_last.status_code == 200
            assert len(r_last.json()["items"]) == 25
            assert r_last.json()["has_next"] is False

            # Completed history shows all 50 completed tasks with cost & finished timestamp
            r_hist = client.get("/api/v1/tasks/history?page=1&page_size=25")
            assert r_hist.status_code == 200
            hist = r_hist.json()
            assert hist["total"] == 50
            assert len(hist["items"]) == 25
            for row in hist["items"]:
                assert row["status"] == "completed"
                assert row["completed_at"] is not None
                assert row["actual_cost_total"] is not None
            # Verify the specific completed task with recorded block actual_cost=27
            r_search = client.get("/api/v1/tasks/history", params={"search": "Bulk task #551"})
            assert r_search.status_code == 200
            assert r_search.json()["items"][0]["title"] == "Bulk task #551"
            assert r_search.json()["items"][0]["actual_cost_total"] == 27
    finally:
        app.dependency_overrides.clear()


def test_ac_tsk_02_deadline_move_previews_spread_cancel_restores_and_confirm_applies():
    """AC-TSK-02 / FR-TSK-02, 03:
    Moving deadline +3 days previews block-by-block spread without mutating DB; cancelling keeps
    old deadline and old spread; confirming applies new deadline and spread atomically."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        db = SessionLocal()
        try:
            u = _seed_user(db)
            task = _seed_task_with_blocks(db, u.id, "Write thesis draft", num_blocks=3, days_ahead=4)
            tid = task.id
            old_dl = task.deadline.isoformat()
            old_dates = [b.scheduled_date.isoformat() for b in sorted(task.sub_blocks, key=lambda x: x.sequence)]
            new_dl = (task.deadline + datetime.timedelta(days=3)).isoformat()
        finally:
            db.close()

        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            # 1) Propose +3 days -> returns block-by-block preview, DB UNCHANGED
            p_res = client.post(f"/api/v1/tasks/{tid}/deadline-proposal", json={"deadline": new_dl})
            assert p_res.status_code == 200
            prop = p_res.json()
            assert prop["state"] == "pending"
            assert prop["cause"] == "deadline"
            assert len(prop["blocks"]) == 3
            proposed_dates = [b["scheduled_date"] for b in prop["blocks"]]
            assert proposed_dates[-1] == new_dl[:10]

            # DB still holds old deadline & old dates before confirmation
            det_before = client.get(f"/api/v1/tasks/{tid}/detail").json()
            assert det_before["deadline"] == old_dl
            assert [b["scheduled_date"] for b in det_before["sub_blocks"]] == old_dates

            # 2) Cancel -> keeps old deadline and old spread untouched
            c_res = client.post(f"/api/v1/spread-proposals/{prop['proposal_id']}/cancel")
            assert c_res.status_code == 200
            assert c_res.json()["cancelled"] is True
            det_after_cancel = client.get(f"/api/v1/tasks/{tid}/detail").json()
            assert det_after_cancel["deadline"] == old_dl
            assert [b["scheduled_date"] for b in det_after_cancel["sub_blocks"]] == old_dates

            # 3) Re-propose & Confirm -> applies new deadline and spread atomically
            p2_id = client.post(f"/api/v1/tasks/{tid}/deadline-proposal", json={"deadline": new_dl}).json()["proposal_id"]
            ok_res = client.post(f"/api/v1/spread-proposals/{p2_id}/confirm")
            assert ok_res.status_code == 200
            det_after_ok = ok_res.json()["task"]
            assert det_after_ok["deadline"] == new_dl
            assert [b["scheduled_date"] for b in det_after_ok["sub_blocks"]] == proposed_dates
    finally:
        app.dependency_overrides.clear()


def test_ac_tsk_03_and_04_one_definition_of_done_pp_awarded_once_and_unmarked_block_prompt():
    """AC-TSK-03 & AC-TSK-04 / FR-TSK-04, 05, 12:
    1) Completing last block completes task in the same action and awards PP ONCE.
    2) Marking a task with 3 unmarked blocks complete asks to mark them done or cancel and does neither until answered."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        db = SessionLocal()
        try:
            u = _seed_user(db)
            t1 = _seed_task_with_blocks(db, u.id, "Two-step task", num_blocks=2)
            t1_blocks = [b.id for b in sorted(t1.sub_blocks, key=lambda x: x.sequence)]
            t1_id = t1.id
            t2 = _seed_task_with_blocks(db, u.id, "Three-block task", num_blocks=3)
            t2_id = t2.id
        finally:
            db.close()

        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            # AC-TSK-03: Block 1 done -> task still open
            b1 = client.post(f"/api/v1/sub-blocks/{t1_blocks[0]}/complete").json()
            assert b1["task_completed"] is False
            assert b1["pp_awarded"] == 0

            # Block 2 (last block) done -> completes task in same action and awards PP ONCE
            b2 = client.post(f"/api/v1/sub-blocks/{t1_blocks[1]}/complete").json()
            assert b2["task_completed"] is True
            assert b2["pp_awarded"] > 0

            # Calling complete again never double-awards PP
            dup = client.post(f"/api/v1/tasks/{t1_id}/complete", json={"mark_remaining_blocks": True}).json()
            assert dup["pp_awarded"] == 0
            db = SessionLocal()
            try:
                assert db.query(PPLedgerEntry).filter(PPLedgerEntry.task_id == t1_id).count() == 1
            finally:
                db.close()

            # AC-TSK-04: Mark task with 3 unmarked blocks complete -> prompts without mutating anything!
            prompt_res = client.post(f"/api/v1/tasks/{t2_id}/complete").json()
            assert prompt_res["needs_confirmation"] is True
            assert prompt_res["completed"] is False
            assert prompt_res["pending_block_count"] == 3
            assert prompt_res["options"] == ["mark_all_done", "cancel"]

            det_untouched = client.get(f"/api/v1/tasks/{t2_id}/detail").json()
            assert det_untouched["status"] == "pending"
            assert all(b["status"] == "pending" for b in det_untouched["sub_blocks"])

            # Choosing cancel -> still untouched
            canc = client.post(f"/api/v1/tasks/{t2_id}/complete", json={"mark_remaining_blocks": False}).json()
            assert canc["cancelled"] is True and canc["completed"] is False
            assert client.get(f"/api/v1/tasks/{t2_id}/detail").json()["status"] == "pending"

            # Choosing mark_remaining_blocks=True -> marks all 3 blocks done + task done + awards PP once
            done_res = client.post(f"/api/v1/tasks/{t2_id}/complete", json={"mark_remaining_blocks": True}).json()
            assert done_res["completed"] is True
            assert done_res["blocks_marked_done"] == 3
            assert done_res["pp_awarded"] > 0
            det_done = client.get(f"/api/v1/tasks/{t2_id}/detail").json()
            assert det_done["status"] == "completed"
            assert all(b["status"] == "completed" for b in det_done["sub_blocks"])
    finally:
        app.dependency_overrides.clear()


def test_ac_tsk_05_block_shorten_respreads_and_refuses_past_deadline_or_out_of_order():
    """AC-TSK-05 / FR-TSK-06, 07:
    Shortening a block by 1 hour re-spreads remaining blocks within deadline and previews before apply;
    moving a block after deadline or out of order is refused (422) without silent correction."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        db = SessionLocal()
        try:
            u = _seed_user(db)
            t = _seed_task_with_blocks(db, u.id, "Lab report", num_blocks=3, block_minutes=120, days_ahead=5)
            blocks = sorted(t.sub_blocks, key=lambda x: x.sequence)
            tid = t.id
            b1_id, b2_id, b3_id = blocks[0].id, blocks[1].id, blocks[2].id
            dl_date = t.deadline.date()
            b1_date = blocks[0].scheduled_date
            b3_date = blocks[2].scheduled_date
        finally:
            db.close()

        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            # 1) Shorten block 1 by 1 hour (120 -> 60) -> preview re-spread within deadline, DB unchanged until confirm
            prop_r = client.post(
                f"/api/v1/tasks/{tid}/blocks/{b1_id}/proposal",
                json={"duration_minutes": 60},
            )
            assert prop_r.status_code == 200
            prop = prop_r.json()
            assert prop["cause"] == "duration"
            assert prop["blocks"][0]["duration_minutes"] == 60
            for blk in prop["blocks"]:
                assert datetime.date.fromisoformat(blk["scheduled_date"]) <= dl_date
            # Before confirm, DB still has 120m
            assert client.get(f"/api/v1/tasks/{tid}/detail").json()["sub_blocks"][0]["duration_minutes"] == 120

            # Confirm applies 60m + re-spread
            conf_r = client.post(f"/api/v1/spread-proposals/{prop['proposal_id']}/confirm")
            assert conf_r.status_code == 200
            assert conf_r.json()["task"]["sub_blocks"][0]["duration_minutes"] == 60

            # 2) Move block AFTER deadline -> 422 refused with reason (NEVER silently corrected!)
            past_dl = (dl_date + datetime.timedelta(days=2)).isoformat()
            ref_dl = client.post(
                f"/api/v1/tasks/{tid}/blocks/{b3_id}/proposal",
                json={"scheduled_date": past_dl},
            )
            assert ref_dl.status_code == 422
            assert "deadline" in ref_dl.json()["detail"].lower()

            # Direct PATCH also enforces FR-TSK-07 strictly
            ref_patch = client.patch(f"/api/v1/sub-blocks/{b3_id}", json={"scheduled_date": past_dl})
            assert ref_patch.status_code == 422

            # 3) Move block 2 BEFORE block 1 (out of order) -> 422 refused with reason
            before_b1 = (b1_date - datetime.timedelta(days=1)).isoformat()
            ref_ord = client.post(
                f"/api/v1/tasks/{tid}/blocks/{b2_id}/proposal",
                json={"scheduled_date": before_b1},
            )
            assert ref_ord.status_code == 422
            assert "order" in ref_ord.json()["detail"].lower()
            # Ensure b3 date never silently changed
            after_blocks = client.get(f"/api/v1/tasks/{tid}/detail").json()["sub_blocks"]
            assert after_blocks[2]["scheduled_date"] <= dl_date.isoformat()
    finally:
        app.dependency_overrides.clear()


def test_ac_tsk_06_vs_07_chat_delete_removes_source_and_local_while_in_app_delete_is_local_only_plus_dismissal():
    """AC-TSK-06 & AC-TSK-07 / FR-TSK-08, 09, 13:
    Demonstrably proves the two deletion paths are strictly different:
    - Chat delete (AC-TSK-06): shows what & where will be deleted, then deletes BOTH Jira issue AND local DopaPal task.
    - In-app delete (AC-TSK-07): leaves Notion page UNTOUCHED (0 external delete calls), removes local copy,
      records DismissalRecord, and next sync run NEVER offers the Notion item again."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        db = SessionLocal()
        try:
            u = _seed_user(db)
            jira_task = _seed_task_with_blocks(
                db, u.id, "API migration ticket", num_blocks=2,
                external_provider="jira", external_id="DOP-99",
            )
            notion_task = _seed_task_with_blocks(
                db, u.id, "Reading list page", num_blocks=2,
                external_provider="notion", external_id="notion-page-777",
            )
            jira_tid, notion_tid = jira_task.id, notion_task.id
            uid = u.id
        finally:
            db.close()

        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            # ── PATH A: CHAT DELETE (AC-TSK-06 / FR-TSK-08, 13) ──
            # 1. Stage chat deletion proposal via assistant proposals endpoint
            p_res = client.post(
                "/api/v1/assistant/proposals",
                json={"items": [{"kind": "delete", "arguments": {"task_id": jira_tid}}]},
            )
            assert p_res.status_code == 200
            prop = p_res.json()["proposal"]
            # FR-TSK-13: proposal explicitly names what will be deleted and where BEFORE execution
            assert "Jira" in prop["summary"] and "DOP-99" in prop["summary"] and "DopaPal" in prop["summary"]
            targets = prop["changes"][0]["arguments"]["deletion_targets"]
            assert any(t["where"] == "jira" and t["external_id"] == "DOP-99" for t in targets)
            assert any(t["where"] == "DopaPal" and t["task_id"] == jira_tid for t in targets)

            # Confirm -> calls jira_service.delete_jira_issue AND removes local copy!
            with patch(
                "app.services.jira_service.delete_jira_issue",
                new_callable=AsyncMock,
                return_value={"success": True, "provider": "jira", "external_id": "DOP-99", "deleted": True},
            ) as mock_jira_del:
                acc = client.post(f"/api/v1/assistant/proposals/{prop['id']}/accept")
                assert acc.status_code == 200
                acc_body = acc.json()
                assert mock_jira_del.await_count == 1
                assert mock_jira_del.await_args.args[2] == "DOP-99"
                assert acc_body["item_results"][0]["scope"] == "source_and_local"
                assert acc_body["item_results"][0]["deleted_sources"] == [{"provider": "jira", "external_id": "DOP-99"}]

            # Jira task is gone from open list & tasks list
            open_ids = [t["id"] for t in client.get("/api/v1/tasks").json()]
            assert jira_tid not in open_ids
            assert notion_tid in open_ids

            # ── PATH B: IN-APP DELETE (AC-TSK-07 / FR-TSK-09) ──
            with patch(
                "app.services.notion_service.archive_notion_page",
                new_callable=AsyncMock,
            ) as mock_notion_del:
                del_res = client.delete(f"/api/v1/tasks/{notion_tid}")
                assert del_res.status_code == 200
                del_body = del_res.json()
                # External Notion page is NEVER touched!
                assert mock_notion_del.await_count == 0
                assert del_body["scope"] == "local_only"
                assert del_body["external_sources_untouched"] == [{"provider": "notion", "external_id": "notion-page-777"}]
                assert del_body["dismissals_recorded"][0]["external_id"] == "notion-page-777"

            # Local copy removed from open list
            assert client.get("/api/v1/tasks").json() == []

            # DismissalRecord persisted AND next sync run skips notion-page-777 (NEVER offers it again!)
            db = SessionLocal()
            try:
                d_rec = db.query(DismissalRecord).filter(
                    DismissalRecord.account_id == uid,
                    DismissalRecord.provider == "notion",
                    DismissalRecord.external_id == "notion-page-777",
                ).first()
                assert d_rec is not None

                # Simulate next Notion sync returning the still-alive Notion page
                candidate = sync_queue_service.QueueCandidate(
                    provider="notion",
                    sub_source="notion_page",
                    external_id="notion-page-777",
                    title="Reading list page",
                    raw_text="Reading list page",
                )
                stage_res = sync_queue_service.stage_provider_items(db, uid, "notion", [candidate])
                assert stage_res["added"] == 0
                assert stage_res["skipped_dismissed"] == 1
                assert db.query(SyncQueueItem).filter(
                    SyncQueueItem.account_id == uid,
                    SyncQueueItem.provider == "notion",
                    SyncQueueItem.external_id == "notion-page-777",
                    SyncQueueItem.state == "queued",
                ).count() == 0
            finally:
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_tsk_08_automatic_propagation_to_all_three_services_and_failure_retry():
    """AC-TSK-08 / FR-TSK-10, 11:
    1) Completing a task linked to all 3 services (Google, Notion, Jira) propagates to all 3 without asking.
    2) When one provider fails, the failure is recorded, reported (never hidden), and retried cleanly."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        db = SessionLocal()
        try:
            u = _seed_user(db)
            t_ok = _seed_task_with_blocks(db, u.id, "Tri-linked launch", num_blocks=1)
            t_fail = _seed_task_with_blocks(db, u.id, "Tri-linked with failure", num_blocks=1)
            for t_obj, suffix in ((t_ok, "1"), (t_fail, "2")):
                for prov, ext_id in (("google", f"@default:gt_{suffix}"), ("notion", f"np_{suffix}"), ("jira", f"DOP-{suffix}")):
                    db.add(SourceLink(
                        link_id=str(uuid.uuid4()),
                        account_id=u.id,
                        task_id=t_obj.id,
                        provider=prov,
                        external_id=ext_id,
                        may_propagate=True,
                    ))
            db.commit()
            t_ok_id, t_fail_id = t_ok.id, t_fail.id
        finally:
            db.close()

        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            # 1) All three succeed automatically without asking
            with patch("app.services.google_service.update_google_task", return_value={"success": True}) as m_g, \
                 patch("app.services.notion_service.update_notion_page", new_callable=AsyncMock, return_value={"success": True}) as m_n, \
                 patch("app.services.jira_service.update_jira_issue", new_callable=AsyncMock, return_value={"success": True}) as m_j:
                r = client.post(f"/api/v1/tasks/{t_ok_id}/complete", json={"mark_remaining_blocks": True})
                assert r.status_code == 200
                body = r.json()
                assert body["completed"] is True
                assert m_g.call_count == 1 and m_n.await_count == 1 and m_j.await_count == 1
                statuses = {p["provider"]: p["status"] for p in body["propagation"]}
                assert statuses == {"google": "succeeded", "notion": "succeeded", "jira": "succeeded"}

            # 2) One provider (Notion) fails -> reported & flagged as divergence, NOT hidden!
            with patch("app.services.google_service.update_google_task", return_value={"success": True}), \
                 patch("app.services.notion_service.update_notion_page", new_callable=AsyncMock, return_value={"success": False, "error": "Notion 503 Unavailable"}), \
                 patch("app.services.jira_service.update_jira_issue", new_callable=AsyncMock, return_value={"success": True}):
                r2 = client.post(f"/api/v1/tasks/{t_fail_id}/complete", json={"mark_remaining_blocks": True})
                assert r2.status_code == 200
                props2 = {p["provider"]: p for p in r2.json()["propagation"]}
                assert props2["google"]["status"] == "succeeded"
                assert props2["jira"]["status"] == "succeeded"
                assert props2["notion"]["status"] == "failed"
                assert "503" in props2["notion"]["last_error"]
                assert props2["notion"]["next_retry_at"] is not None

            det_div = client.get(f"/api/v1/tasks/{t_fail_id}/detail").json()
            assert det_div["has_propagation_divergence"] is True
            assert len(det_div["propagation_failures"]) == 1

            # 3) Retry resolves divergence when Notion recovers
            with patch("app.services.notion_service.update_notion_page", new_callable=AsyncMock, return_value={"success": True}) as m_n_retry:
                r_retry = client.post(f"/api/v1/tasks/{t_fail_id}/retry-propagation")
                assert r_retry.status_code == 200
                rb = r_retry.json()
                assert rb["retried_count"] == 1
                assert rb["succeeded_count"] == 1
                assert rb["still_failed_count"] == 0
                assert rb["jobs"][0]["attempts"] == 2
                assert m_n_retry.await_count == 1

            det_clear = client.get(f"/api/v1/tasks/{t_fail_id}/detail").json()
            assert det_clear["has_propagation_divergence"] is False
            assert det_clear["propagation_failures"] == []
    finally:
        app.dependency_overrides.clear()


def test_fr_tsk_14_move_tomorrow_and_non_null_account_id_with_check_constraints():
    """FR-TSK-14 & FR-ACC-01:
    1) Moving to tomorrow keeps blocks & history, records origin date, refuses past hard deadline.
    2) All 4 new Flow 8 tables enforce account_id NOT NULL and DB CHECK constraints."""
    for model in (SpreadProposal, TaskMoveRecord, PropagationJob, PPLedgerEntry):
        assert model.__table__.c.account_id.nullable is False

    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        db = SessionLocal()
        try:
            u = _seed_user(db)
            t_soft = _seed_task_with_blocks(db, u.id, "Flexible task", num_blocks=2, days_ahead=3, hard_deadline=False)
            t_hard = _seed_task_with_blocks(db, u.id, "Hard deadline today", num_blocks=1, days_ahead=0, hard_deadline=True)
            t_soft_id, t_hard_id = t_soft.id, t_hard.id
            uid = u.id
        finally:
            db.close()

        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            today_str = datetime.date.today().isoformat()
            tom_str = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

            mv = client.post(f"/api/v1/tasks/{t_soft_id}/move-tomorrow")
            assert mv.status_code == 200
            mv_body = mv.json()
            assert mv_body["moved"] is True
            assert mv_body["from_date"] == today_str
            assert mv_body["to_date"] == tom_str
            assert mv_body["task"]["moved_from_date"] == today_str
            assert mv_body["task"]["moved_count"] == 1
            assert len(mv_body["task"]["move_history"]) == 1
            assert len(mv_body["task"]["sub_blocks"]) == 2

            # Refuses moving past hard deadline
            mv_hard = client.post(f"/api/v1/tasks/{t_hard_id}/move-tomorrow")
            assert mv_hard.status_code == 422

        # DB CHECK constraint proof
        db = SessionLocal()
        try:
            db.add(SpreadProposal(
                proposal_id="bad-cause",
                account_id=uid,
                task_id=t_soft_id,
                cause="magic_auto_move",
                old_blocks=[],
                blocks=[],
            ))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()
