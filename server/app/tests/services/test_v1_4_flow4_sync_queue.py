"""Tests for SRS v1.4 Flow 4 (The Daily Sync Queue: FR-SYN-01..13, AC-SYN-01..06) and non-null account_id scoping."""

from __future__ import annotations

import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.integration import IntegrationToken
from app.models.interrupt import BubbleQueueItem, InterruptEvent
from app.models.sync import DismissalRecord, SourceLink, SyncQueueItem, SyncRun
from app.models.task import Task
from app.models.user import User
from app.services import integration_service, sync_queue_service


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


def _connect_all_three(db, user_id: int):
    now = datetime.datetime.utcnow()
    future = now + datetime.timedelta(hours=2)
    db.add_all([
        IntegrationToken(
            user_id=user_id,
            provider="google",
            access_token_enc=integration_service.encrypt_token("g_tok"),
            refresh_token_enc=integration_service.encrypt_token("g_ref"),
            expires_at=future,
            settings_json={},
        ),
        IntegrationToken(
            user_id=user_id,
            provider="notion",
            access_token_enc=integration_service.encrypt_token("n_tok"),
            expires_at=future,
            settings_json={"notion_database_id": "db-123"},
        ),
        IntegrationToken(
            user_id=user_id,
            provider="jira",
            access_token_enc=integration_service.encrypt_token("j_tok"),
            expires_at=future,
            settings_json={"jira_instance_url": "https://team.atlassian.net", "jira_email": "me@team.com"},
        ),
    ])
    db.commit()


def _sample_google_tasks():
    return [
        {
            "id": "gt-1",
            "_list_id": "@default",
            "_list_title": "My Tasks",
            "title": "Submit lab report",
            "notes": "Takes 2 hours",
            "due": "2026-12-30T17:00:00Z",
            "status": "needsAction",
            "selfLink": "https://tasks.googleapis.com/gt-1",
        }
    ]


def _sample_google_events():
    return [
        {
            "id": "ev-1",
            "summary": "Review thesis draft deadline",
            "description": "Prepare final review comments with advisor",
            "start": {"dateTime": "2026-12-29T14:00:00Z"},
            "end": {"dateTime": "2026-12-29T15:00:00Z"},
            "htmlLink": "https://calendar.google.com/ev-1",
        }
    ]


def _sample_notion_pages():
    return [
        {
            "id": "np-1",
            "url": "https://notion.so/np-1",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Prepare architecture slides"}]},
                "Due Date": {"type": "date", "date": None},  # Deliberately no date!
                "Tags": {"type": "select", "select": {"name": "Design"}},
            },
        }
    ]


def _sample_jira_issues():
    return [
        {
            "id": "1001",
            "key": "DP-42",
            "fields": {
                "summary": "Fix payment webhook retry logic",
                "duedate": "2026-12-28",
                "priority": {"name": "High"},
                "status": {"name": "In Progress"},
                "labels": ["backend"],
                "issuetype": {"name": "Task"},
            },
        }
    ]


def test_ac_syn_01_all_three_services_stage_into_queue_zero_tasks_created_and_preopen_count():
    """AC-SYN-01 (FR-SYN-01, 02, 11): All 3 services sync -> task list unchanged, items grouped by service,
    size stated before opening (summary + quiet bubble notice), zero interrupts raised."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            # Seed user and connect all three services before issuing real session
            db = SessionLocal()
            user = User(email="syn1@d.app", name="S1", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            syn1_uid = user.id
            _connect_all_three(db, syn1_uid)
            before_tasks = db.query(Task).count()
            db.close()

            with make_authenticated_client(app, SessionLocal, user_id=syn1_uid) as client:

                with patch("app.services.google_service.fetch_tasks", return_value=_sample_google_tasks()), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=_sample_google_events()), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=_sample_notion_pages()), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=_sample_jira_issues()):
                    run_resp = client.post("/api/v1/sync/queue/run")
                    assert run_resp.status_code == 200
                    body = run_resp.json()

                # Task list MUST remain completely unchanged (FR-SYN-01)
                db = SessionLocal()
                assert db.query(Task).count() == before_tasks == 0
                # Quiet bubble notice holds the count before opening; zero interrupts raised (FR-SYN-11, FR-INT-01..02)
                assert db.query(InterruptEvent).count() == 0
                bubble_notice = (
                    db.query(BubbleQueueItem)
                    .filter(BubbleQueueItem.kind == "sync_findings", BubbleQueueItem.status == "waiting")
                    .first()
                )
                assert bubble_notice is not None
                assert bubble_notice.payload_json["queued_count"] == 4
                db.close()

                # Pre-open summary reports exact count before queue is opened
                summary = client.get("/api/v1/sync/queue/summary").json()
                assert summary["total_count"] == 4
                assert set(summary["connected_services"]) == {"google", "jira", "notion"}

                # Queue holds all 4 items grouped by service
                q = body["queue"]
                assert q["total_count"] == 4
                group_map = {g["provider"]: g["count"] for g in q["groups"]}
                assert group_map == {"google": 2, "notion": 1, "jira": 1}
    finally:
        app.dependency_overrides.clear()


def test_ac_syn_02_fields_confidence_ordering_no_llm_and_reopen_order_persistence():
    """AC-SYN-02 (FR-SYN-03, 04, 12): service, title, date, parser confidence (no LLM), default order by confidence,
    reordering by date survives reopening the queue and resets default tomorrow."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="syn2@d.app", name="S2", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            _connect_all_three(db, user.id)
            uid = user.id
            db.close()

            with make_authenticated_client(app, SessionLocal, user_id=uid) as client1:
                with patch("app.services.google_service.fetch_tasks", return_value=_sample_google_tasks()), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=_sample_google_events()), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=_sample_notion_pages()), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=_sample_jira_issues()):
                    client1.post("/api/v1/sync/queue/run")

                q_default = client1.get("/api/v1/sync/queue").json()
                assert q_default["order"] == "confidence"
                items = q_default["items"]
                assert len(items) == 4
                for it in items:
                    assert it["provider"] in ("google", "notion", "jira")
                    assert it["title"]
                    assert 0.0 < it["confidence"] <= 1.0
                # Confidence descending
                confs = [it["confidence"] for it in items]
                assert confs == sorted(confs, reverse=True)
                # Notion item had NO date -> item_date MUST be None (Rule #5: never invent +7 days!)
                notion_it = next(it for it in items if it["provider"] == "notion")
                assert notion_it["item_date"] is None
                assert notion_it["deadline_at"] is None

                # Reorder by date
                r_ord = client1.patch("/api/v1/sync/queue/order", json={"order": "date"})
                assert r_ord.status_code == 200
                assert r_ord.json()["order"] == "date"

            # Reopen queue in a fresh client session -> order stays 'date'
            with make_authenticated_client(app, SessionLocal, user_id=uid) as client2:
                q_reopened = client2.get("/api/v1/sync/queue").json()
                assert q_reopened["order"] == "date"
                dated = [it["item_date"] for it in q_reopened["items"] if it["item_date"] is not None]
                assert dated == sorted(dated)
                # Null-dated Notion item sorts after dated items
                assert q_reopened["items"][-1]["item_date"] is None

            # Tomorrow defaults back to confidence (UC-SYN-01 A2)
            db = SessionLocal()
            tomorrow = datetime.date.today() + datetime.timedelta(days=1)
            assert sync_queue_service.get_queue_order_pref(db, uid, today=tomorrow) == "confidence"
            db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_syn_03_and_05_dismiss_permanent_records_reason_downranks_similar_and_never_touches_source():
    """AC-SYN-03 & AC-SYN-05 (FR-SYN-05, 06, 08): Dismiss as 'not_mine' -> permanent across next run,
    reason recorded, similar item ranked lower, and ZERO outbound HTTP calls to source."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="syn3@d.app", name="S3", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            _connect_all_three(db, user.id)
            db.close()

            with make_authenticated_client(app, SessionLocal) as client:
                with patch("app.services.google_service.fetch_tasks", return_value=[]), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=[]), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=[]), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=_sample_jira_issues()):
                    run1 = client.post("/api/v1/sync/queue/run").json()

                jira_item = run1["queue"]["items"][0]
                initial_conf = jira_item["confidence"]

                # Dismiss with outbound HTTP sabotaged -> proves ZERO outbound writes to Jira (FR-SYN-08, AC-SYN-05)
                orig_sync_send = httpx.Client.send

                def _guard_sync_send(self, request, *args, **kwargs):
                    if request.url.host != "testserver":
                        raise AssertionError(f"Dismissal MUST NEVER contact external source service: {request.url}")
                    return orig_sync_send(self, request, *args, **kwargs)

                def _forbid_async(*args, **kwargs):
                    raise AssertionError("Dismissal MUST NEVER contact external source service!")

                with patch.object(httpx.Client, "send", _guard_sync_send), \
                     patch.object(httpx.AsyncClient, "send", side_effect=_forbid_async):
                    r_dis = client.post(
                        f"/api/v1/sync/queue/{jira_item['item_id']}/dismiss",
                        json={"reason": "not_mine"},
                    )
                    assert r_dis.status_code == 200
                    assert r_dis.json()["reason"] == "not_mine"
                    assert r_dis.json()["remaining_count"] == 0

                # Next run returns BOTH the dismissed issue (still intact in Jira) AND a new similar-shape Jira issue
                next_jira_issues = _sample_jira_issues() + [
                    {
                        "id": "1002",
                        "key": "DP-43",
                        "fields": {
                            "summary": "Fix webhook timeout alert",
                            "duedate": "2026-12-28",
                            "priority": {"name": "High"},
                            "status": {"name": "In Progress"},
                            "labels": ["backend"],
                            "issuetype": {"name": "Task"},
                        },
                    }
                ]
                with patch("app.services.google_service.fetch_tasks", return_value=[]), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=[]), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=[]), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=next_jira_issues):
                    run2 = client.post("/api/v1/sync/queue/run").json()

                # Dismissed DP-42 does NOT reappear; only DP-43 appears, and with lower confidence due to FR-SYN-06!
                ext_ids = [it["external_id"] for it in run2["queue"]["items"]]
                assert ext_ids == ["DP-43"]
                assert run2["queue"]["items"][0]["confidence"] < initial_conf

                db = SessionLocal()
                rec = db.query(DismissalRecord).filter(DismissalRecord.external_id == "DP-42").first()
                assert rec is not None and rec.reason == "not_mine"
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_fr_syn_09_item_deleted_at_source_leaves_queue_on_next_run_with_zero_ghosts():
    """FR-SYN-09: Items deleted at Google, Notion, or Jira leave the queue on the next run with zero ghosts
    and zero fake dismissal records (source deletion != user dismissal)."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="syn9@d.app", name="S9", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            _connect_all_three(db, user.id)
            db.close()

            with make_authenticated_client(app, SessionLocal) as client:
                # Run 1: all 4 items arrive from Google Tasks, Google Calendar, Notion, Jira
                with patch("app.services.google_service.fetch_tasks", return_value=_sample_google_tasks()), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=_sample_google_events()), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=_sample_notion_pages()), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=_sample_jira_issues()):
                    r1 = client.post("/api/v1/sync/queue/run").json()
                    assert r1["queue"]["total_count"] == 4

                # Run 2: Google Task, Notion page, and Jira issue were ALL deleted at their sources;
                # only the Google Calendar event still exists.
                with patch("app.services.google_service.fetch_tasks", return_value=[]), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=_sample_google_events()), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=[]), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=[]):
                    r2 = client.post("/api/v1/sync/queue/run").json()
                    assert r2["queue"]["total_count"] == 1
                    assert [it["external_id"] for it in r2["queue"]["items"]] == ["ev-1"]

                # DB check: zero ghost rows remain in sync_queue_items, zero fake dismissals, zero tasks
                db = SessionLocal()
                remaining_rows = db.query(SyncQueueItem).all()
                assert len(remaining_rows) == 1
                assert remaining_rows[0].external_id == "ev-1"
                assert db.query(DismissalRecord).count() == 0
                assert db.query(Task).count() == 0
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_syn_04_keep_opens_draft_no_task_until_confirm_then_creates_task_and_source_link():
    """AC-SYN-04 (FR-SYN-07, UC-SYN-02): Keeping a queued item creates a Flow 1 draft (zero tasks);
    confirming creates one linked Task + SourceLink; discarding a kept draft creates zero tasks."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="syn4@d.app", name="S4", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            _connect_all_three(db, user.id)
            db.close()

            with make_authenticated_client(app, SessionLocal) as client:
                with patch("app.services.google_service.fetch_tasks", return_value=_sample_google_tasks()), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=[]), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=_sample_notion_pages()), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=[]):
                    r1 = client.post("/api/v1/sync/queue/run").json()

                items = {it["provider"]: it for it in r1["queue"]["items"]}

                # Keep Notion item (which has NO deadline) -> creates TaskDraft with needs_deadline=True, 0 tasks
                keep_n = client.post(f"/api/v1/sync/queue/{items['notion']['item_id']}/keep")
                assert keep_n.status_code == 200
                draft_n = keep_n.json()["draft"]
                assert draft_n["deadline"] is None
                assert draft_n["needs_deadline"] is True
                assert draft_n["external_id"] == "np-1"

                db = SessionLocal()
                assert db.query(Task).count() == 0
                db.close()

                # Confirming without deadline is refused (FR-CAP-05)
                bad_confirm = client.post(f"/api/v1/drafts/{draft_n['id']}/confirm", json={})
                assert bad_confirm.status_code == 400

                # Provide deadline & effort, then confirm -> 1 Task + 1 SourceLink created!
                client.patch(
                    f"/api/v1/drafts/{draft_n['id']}",
                    json={"deadline": "2026-12-31T16:00:00", "estimated_hours": 2.0},
                )
                good_confirm = client.post(f"/api/v1/drafts/{draft_n['id']}/confirm", json={})
                assert good_confirm.status_code == 200
                task_id = good_confirm.json()["task_id"]

                db = SessionLocal()
                assert db.query(Task).count() == 1
                link = db.query(SourceLink).filter(SourceLink.task_id == task_id).first()
                assert link is not None
                assert link.provider == "notion"
                assert link.external_id == "np-1"
                assert link.may_propagate is True
                db.close()

                # Keep Google Task item, then DISCARD its draft -> 0 new tasks & dismissed (UC-SYN-02 A2)
                keep_g = client.post(f"/api/v1/sync/queue/{items['google']['item_id']}/keep").json()
                disc = client.post(f"/api/v1/drafts/{keep_g['draft']['id']}/discard")
                assert disc.status_code == 200
                db = SessionLocal()
                assert db.query(Task).count() == 1  # Still only the confirmed Notion task
                assert db.query(DismissalRecord).filter(DismissalRecord.provider == "google").count() == 1
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_syn_06_revoked_provider_token_logs_one_failure_line_and_keeps_other_services_intact():
    """AC-SYN-06 (FR-SYN-10, 13): Notion token revoked (HTTP 401) -> 1 failure line naming Notion & next attempt,
    Google & Jira items still arrive intact, manual re-run recovers cleanly."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6, p7:
            db = SessionLocal()
            user = User(email="syn6@d.app", name="S6", language="en", wake_time_pref=datetime.time(7, 30))
            db.add(user)
            db.commit()
            db.refresh(user)
            _connect_all_three(db, user.id)
            db.close()

            req = httpx.Request("POST", "https://api.notion.com/v1/databases/db-123/query")
            resp_401 = httpx.Response(401, request=req, text='{"code":"unauthorized","message":"API token is invalid."}')
            revoked_err = httpx.HTTPStatusError("401 Unauthorized", request=req, response=resp_401)

            with make_authenticated_client(app, SessionLocal) as client:
                with patch("app.services.google_service.fetch_tasks", return_value=_sample_google_tasks()), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=[]), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, side_effect=revoked_err), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=_sample_jira_issues()):
                    r_fail = client.post("/api/v1/sync/queue/run")
                    assert r_fail.status_code == 200
                    body = r_fail.json()

                q = body["queue"]
                assert len(q["failures"]) == 1
                f = q["failures"][0]
                assert f["provider"] == "notion"
                assert f["needs_reconnect"] is True
                assert "Notion" in f["error"]
                assert f["next_attempt_at"] is not None

                # Google & Jira items are still intact in the queue!
                providers = {it["provider"] for it in q["items"]}
                assert providers == {"google", "jira"}
                assert q["total_count"] == 2

                # Manual re-run once Notion token is valid recovers cleanly
                with patch("app.services.google_service.fetch_tasks", return_value=_sample_google_tasks()), \
                     patch("app.services.google_service.fetch_calendar_events", return_value=[]), \
                     patch("app.services.notion_service._query_notion_database", new_callable=AsyncMock, return_value=_sample_notion_pages()), \
                     patch("app.services.jira_service.fetch_jira_issues", new_callable=AsyncMock, return_value=_sample_jira_issues()):
                    r_ok = client.post("/api/v1/sync/queue/run").json()
                assert r_ok["queue"]["failures"] == []
                assert r_ok["queue"]["total_count"] == 3
    finally:
        app.dependency_overrides.clear()


def test_flow4_tables_strictly_scoped_by_non_null_account_id_and_db_constraints():
    """FR-ACC-01: all 4 Flow 4 tables carry non-null account_id, isolate accounts, and enforce CHECK constraints."""
    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        u1 = User(email="f4a@d.app", name="A", language="en", wake_time_pref=datetime.time(7, 30))
        u2 = User(email="f4b@d.app", name="B", language="en", wake_time_pref=datetime.time(7, 30))
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)

        sync_queue_service.stage_provider_items(
            db, u1.id, "jira",
            [sync_queue_service.QueueCandidate(provider="jira", sub_source="jira", external_id="A-1", title="Account 1 ticket", raw_text="Account 1 ticket")],
        )
        sync_queue_service.stage_provider_items(
            db, u2.id, "notion",
            [sync_queue_service.QueueCandidate(provider="notion", sub_source="notion", external_id="B-1", title="Account 2 page", raw_text="Account 2 page")],
        )

        q1 = sync_queue_service.get_sync_queue(db, u1.id)
        q2 = sync_queue_service.get_sync_queue(db, u2.id)
        assert [i["external_id"] for i in q1["items"]] == ["A-1"]
        assert [i["external_id"] for i in q2["items"]] == ["B-1"]

        # Account 2 cannot dismiss Account 1's queue item
        row, rec, err = sync_queue_service.dismiss_queue_item(db, u2.id, q1["items"][0]["item_id"], reason="not_mine")
        assert row is None and err is not None

        # DB CHECK constraint rejects invalid dismissal reason
        db.add(DismissalRecord(account_id=u1.id, provider="jira", external_id="BAD-1", reason="boring"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        for model in (SyncRun, SyncQueueItem, DismissalRecord, SourceLink):
            for r in db.query(model).all():
                assert r.account_id is not None
    finally:
        db.close()
        app.dependency_overrides.clear()
