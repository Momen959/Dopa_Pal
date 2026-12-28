"""Tests for SRS v1.4 Flow 3 (Interruptions: FR-INT-01..10, AC-INT-01..05) and non-null account_id scoping."""

from __future__ import annotations

import datetime
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.interrupt import (
    BubbleQueueItem,
    FocusModeRecord,
    InterruptEvent,
    NotificationPreference,
)
from app.models.task import Task
from app.models.user import User
from app.services import day_service, focus_mode, interrupt_service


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
        patch("app.main._periodic_google_sync", new_callable=AsyncMock),
        patch("app.main._periodic_notion_sync", new_callable=AsyncMock),
        patch("app.main._periodic_jira_sync", new_callable=AsyncMock),
    )


def test_ac_int_01_only_checkup_and_closeout_open_everything_else_waits_in_bubble_queue():
    """AC-INT-01 (FR-INT-01, 02): sync, PP, assistant proposals wait quietly; only checkup & closeout open."""
    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        user = User(email="int1@d.app", name="I1", language="en", wake_time_pref=datetime.time(7, 30))
        db.add(user)
        db.commit()
        db.refresh(user)

        morning = datetime.datetime.combine(datetime.date.today(), datetime.time(8, 0))
        # Non-interrupt events over the day
        for kind, title, msg in (
            ("sync_findings", "Sync found 14 items", "Google, Notion, Jira"),
            ("pp_earned", "Earned 20 PP", "Balance updated quietly"),
            ("assistant_proposal", "Split thesis task", "Proposal waiting in chat"),
            ("orb_remark", "Orb comment", "Quiet note"),
            ("overdue_task", "Old item", "Still waiting"),
        ):
            r = interrupt_service.route_event(db, user.id, kind=kind, title=title, message=msg, now=morning)
            assert r["decision"] == "queued"
            assert r["interrupt"] is False
            assert r["open_window"] is False
            assert r["play_sound"] is False
            assert r["os_notification"] is False
            assert r["orb_speak"] is False

        # Morning wake time -> check-up opens by itself
        ev1 = interrupt_service.evaluate_interrupts(db, user.id, user, now=morning)
        assert [e["cls"] for e in ev1["active_interrupts"]] == ["checkup"]

        # Complete check-up, spend balance -> close-out opens by itself
        day_service.submit_checkup(db, user.id, user, balance_override=20, use_llm=False)
        day_rec = day_service.get_or_create_day_record(db, user.id, datetime.date.today(), user=user)
        day_rec.balance_spent = 20
        db.commit()

        evening = datetime.datetime.combine(datetime.date.today(), datetime.time(19, 0))
        ev2 = interrupt_service.evaluate_interrupts(db, user.id, user, now=evening)
        delivered_classes = {e["cls"] for e in ev2["active_interrupts"]}
        assert delivered_classes == {"checkup", "closeout"}
        assert ev2["bubble_queue_count"] == 5
        assert ev2["os_notifications_enabled"] is False
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_ac_int_02_only_hard_deadline_within_24h_interrupts_and_fires_once():
    """AC-INT-02 (FR-INT-03, 04): 3-day task & ordinary 10h task do NOT interrupt; 20h hard deadline fires once."""
    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        user = User(email="int2@d.app", name="I2", language="en", wake_time_pref=datetime.time(7, 30))
        db.add(user)
        db.commit()
        db.refresh(user)
        # Mark checkup done so only deadlines are evaluated
        day_service.submit_checkup(db, user.id, user, balance_override=80, use_llm=False)

        now = datetime.datetime(2026, 12, 27, 12, 0, 0)
        t_3days = Task(
            user_id=user.id, title="Due in 3 days (hard)", source_type="manual",
            deadline=now + datetime.timedelta(days=3), hard_deadline=True, estimated_hours=1.0, status="pending",
        )
        t_ordinary_10h = Task(
            user_id=user.id, title="Due in 10 hours (ordinary)", source_type="manual",
            deadline=now + datetime.timedelta(hours=10), hard_deadline=False, estimated_hours=1.0, status="pending",
        )
        t_hard_20h = Task(
            user_id=user.id, title="Exam submission (hard 20h)", source_type="manual",
            deadline=now + datetime.timedelta(hours=20), hard_deadline=True, estimated_hours=2.0, status="pending",
        )
        db.add_all([t_3days, t_ordinary_10h, t_hard_20h])
        db.commit()

        first_eval = interrupt_service.evaluate_interrupts(db, user.id, user, now=now)
        hd_events = [e for e in first_eval["active_interrupts"] if e["cls"] == "hard_deadline"]
        assert len(hd_events) == 1
        assert hd_events[0]["subject_id"] == t_hard_20h.id
        assert hd_events[0]["fired_once"] is True
        assert hd_events[0]["payload"]["actions"] == ["start_now", "move"]

        # Second evaluation does NOT fire a second interrupt (FR-INT-04)
        second_eval = interrupt_service.evaluate_interrupts(db, user.id, user, now=now + datetime.timedelta(minutes=30))
        assert second_eval["newly_delivered"] == []
        assert db.query(InterruptEvent).filter(InterruptEvent.cls == "hard_deadline").count() == 1
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_ac_int_03_notification_preferences_stored_on_server_visible_across_devices():
    """AC-INT-03 (FR-INT-05): preference changed on Device 1 is visible on Device 2 & enforced by gate."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            # Device 1 changes preference
            with make_authenticated_client(app, SessionLocal) as device1:
                r_patch = device1.patch("/api/v1/interrupts/preferences", json={"hard_deadline": False})
                assert r_patch.status_code == 200
                assert r_patch.json()["preferences"]["hard_deadline"] is False

            # Device 2 (brand new client session) sees the exact same server-stored preference
            with make_authenticated_client(app, SessionLocal) as device2:
                r_get = device2.get("/api/v1/interrupts/preferences")
                assert r_get.status_code == 200
                assert r_get.json()["preferences"]["hard_deadline"] is False
                assert r_get.json()["preferences"]["checkup"] is True
    finally:
        app.dependency_overrides.clear()


def test_ac_int_04_focus_mode_survives_restart_holds_hard_deadline_and_delivers_when_ended():
    """AC-INT-04 (FR-INT-06, 07): focus mode survives restart, holds hard deadline, delivers when block ends."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client_before_restart:
                # Enable server-persisted focus mode for 45 minutes
                r_on = client_before_restart.post("/api/v1/interrupts/focus-mode", json={"on": True, "duration_minutes": 45})
                assert r_on.status_code == 200
                assert r_on.json()["focus_mode"]["on"] is True

            # Simulate app/server restart: clear in-memory legacy singleton completely!
            focus_mode.focus_mode_service.toggle_focus_mode(False)
            assert focus_mode.is_focus_mode_active() is False

            # Fresh client after restart still sees Focus Mode ON from DB
            with make_authenticated_client(app, SessionLocal) as client_after_restart:
                st = client_after_restart.get("/api/v1/interrupts/state").json()
                assert st["focus_mode"]["on"] is True

                # Create a hard deadline inside 24h while Focus Mode is active
                db = SessionLocal()
                user = db.query(User).first()
                day_service.submit_checkup(db, user.id, user, balance_override=80, use_llm=False)
                # Ensure close-out doesn't also trigger if test runs after 21:00 local time
                day_rec = day_service.get_or_create_day_record(db, user.id, datetime.date.today(), user=user)
                day_rec.closeout_outcome = "accepted"
                now = datetime.datetime.now()
                t_hd = Task(
                    user_id=user.id,
                    title="Submit final thesis PDF",
                    source_type="manual",
                    deadline=now + datetime.timedelta(hours=12),
                    hard_deadline=True,
                    estimated_hours=1.0,
                    status="pending",
                )
                db.add(t_hd)
                db.commit()
                db.refresh(t_hd)
                hd_id = t_hd.id
                db.close()

                # Evaluate during focus block -> NOTHING delivered, held instead
                ev_during = client_after_restart.post("/api/v1/interrupts/evaluate").json()
                assert ev_during["active_interrupts"] == []
                assert ev_during["held_count"] == 1

                # End focus block -> held hard deadline is delivered immediately!
                r_off = client_after_restart.post("/api/v1/interrupts/focus-mode", json={"on": False}).json()
                assert r_off["focus_mode"]["on"] is False
                assert len(r_off["delivered_interrupts"]) == 1
                assert r_off["delivered_interrupts"][0]["cls"] == "hard_deadline"
                assert r_off["delivered_interrupts"][0]["subject_id"] == hd_id

                # Also verify automatic expiry release when ends_at passes
                db = SessionLocal()
                user = db.query(User).first()
                base = datetime.datetime(2026, 12, 27, 14, 0, 0)
                interrupt_service.set_focus_mode(db, user.id, is_active=True, duration_minutes=30, now=base)
                t_hd2 = Task(
                    user_id=user.id, title="Hard deadline #2", source_type="manual",
                    deadline=base + datetime.timedelta(hours=6), hard_deadline=True, estimated_hours=1.0, status="pending",
                )
                db.add(t_hd2)
                db.commit()
                res_hold = interrupt_service.route_event(
                    db, user.id, kind="hard_deadline", title=t_hd2.title, message="Due soon",
                    subject_id=t_hd2.id, now=base + datetime.timedelta(minutes=10),
                )
                assert res_hold["decision"] == "held_by_focus_mode"
                row_after, released = interrupt_service.get_focus_mode(db, user.id, now=base + datetime.timedelta(minutes=31))
                assert row_after.on is False
                assert len(released) == 1 and released[0].subject_id == t_hd2.id
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_int_05_fourteen_queue_items_quiet_count_no_orb_speech_no_os_notification():
    """AC-INT-05 (FR-INT-08, 09, 10): 14 waiting queue items -> count=14, Orb never speaks, OS empty."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                for i in range(1, 15):
                    r = client.post("/api/v1/interrupts/route", json={
                        "kind": "sync_findings",
                        "title": f"Synced item {i}",
                        "message": "Found by daily sync",
                    })
                    assert r.status_code == 200
                    body = r.json()
                    assert body["decision"] == "queued"
                    assert body["os_notification"] is False
                    assert body["orb_speak"] is False
                    assert body["play_sound"] is False

                st = client.get("/api/v1/interrupts/state").json()
                assert st["bubble_queue_count"] == 14
                assert st["active_interrupts"] == []
                assert st["os_notifications_enabled"] is False

                q = client.get("/api/v1/interrupts/queue").json()
                assert q["count"] == 14

                # Orb unprompted speech gate: ONLY the 3 classes allowed (FR-INT-10)
                db = SessionLocal()
                user = db.query(User).first()
                assert interrupt_service.can_orb_speak_unprompted(db, user.id, "sync_findings") is False
                assert interrupt_service.can_orb_speak_unprompted(db, user.id, "pp_earned") is False
                assert interrupt_service.can_orb_speak_unprompted(db, user.id, "assistant_proposal") is False
                assert interrupt_service.can_orb_speak_unprompted(db, user.id, "checkup") is True
                assert interrupt_service.can_orb_speak_unprompted(db, user.id, "closeout") is True
                assert interrupt_service.can_orb_speak_unprompted(db, user.id, "hard_deadline") is True
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_flow3_tables_strictly_scoped_by_non_null_account_id():
    """FR-ACC-01: all 4 Flow 3 tables carry non-null account_id and isolate accounts cleanly."""
    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        u1 = User(email="f3a@d.app", name="A", language="en", wake_time_pref=datetime.time(7, 30))
        u2 = User(email="f3b@d.app", name="B", language="en", wake_time_pref=datetime.time(7, 30))
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)

        interrupt_service.set_focus_mode(db, u1.id, is_active=True, duration_minutes=30)
        interrupt_service.set_notification_preferences(db, u1.id, {"hard_deadline": False})
        interrupt_service.enqueue_bubble_item(db, u1.id, kind="sync_findings", title="Account 1 item")
        interrupt_service.route_event(db, u2.id, kind="checkup", title="Check-up", message="Morning")

        st1 = interrupt_service.get_interrupt_state(db, u1.id)
        st2 = interrupt_service.get_interrupt_state(db, u2.id)
        assert st1["focus_mode"]["on"] is True and st2["focus_mode"]["on"] is False
        assert st1["preferences"]["hard_deadline"] is False and st2["preferences"]["hard_deadline"] is True
        assert st1["bubble_queue_count"] == 1 and st2["bubble_queue_count"] == 0
        assert len(st1["active_interrupts"]) == 0 and len(st2["active_interrupts"]) == 1

        for model in (InterruptEvent, NotificationPreference, FocusModeRecord, BubbleQueueItem):
            for row in db.query(model).all():
                assert row.account_id is not None
    finally:
        db.close()
        app.dependency_overrides.clear()


def test_server_side_interrupt_scheduler_tick_fires_overnight_hard_deadline_and_focus_release():
    """FR-INT-03, 04, 06, 07: server-side scheduler tick fires overnight 20h hard deadlines and
    releases held interrupts when Focus Mode expires — with ZERO client HTTP requests or polls."""
    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        user = User(email="sched@d.app", name="Sched", language="en", wake_time_pref=datetime.time(7, 30))
        db.add(user)
        db.commit()
        db.refresh(user)

        # Complete check-up for the day so only hard deadlines fire
        day_service.submit_checkup(db, user.id, user, balance_override=80, use_llm=False)

        # Case 1: 20h hard deadline crosses inside 24h overnight while no client is open
        overnight = datetime.datetime(2026, 12, 27, 2, 15, 0)
        t_overnight = Task(
            user_id=user.id,
            title="Overnight hard deadline",
            source_type="manual",
            deadline=overnight + datetime.timedelta(hours=20),
            hard_deadline=True,
            estimated_hours=1.5,
            status="pending",
        )
        db.add(t_overnight)
        db.commit()
        db.refresh(t_overnight)

        tick1 = interrupt_service.run_interrupt_evaluation_tick(db, now=overnight)
        assert len(tick1) == 1
        delivered_classes = [d["event"]["cls"] for d in tick1[0]["newly_delivered"]]
        assert "hard_deadline" in delivered_classes

        # Next tick 30s later does NOT double-fire the same hard deadline (FR-INT-04)
        tick2 = interrupt_service.run_interrupt_evaluation_tick(
            db, now=overnight + datetime.timedelta(seconds=30)
        )
        assert tick2[0]["newly_delivered"] == []

        # Case 2: Focus Mode holds a second hard deadline, then server tick releases it after ends_at
        focus_start = overnight + datetime.timedelta(hours=1)
        interrupt_service.set_focus_mode(db, user.id, is_active=True, duration_minutes=45, now=focus_start)
        t_held = Task(
            user_id=user.id,
            title="Held overnight hard deadline",
            source_type="manual",
            deadline=focus_start + datetime.timedelta(hours=12),
            hard_deadline=True,
            estimated_hours=1.0,
            status="pending",
        )
        db.add(t_held)
        db.commit()
        db.refresh(t_held)

        tick_during = interrupt_service.run_interrupt_evaluation_tick(
            db, now=focus_start + datetime.timedelta(minutes=10)
        )
        assert tick_during[0]["newly_delivered"] == []
        assert len(tick_during[0]["newly_held"]) == 1

        tick_after = interrupt_service.run_interrupt_evaluation_tick(
            db, now=focus_start + datetime.timedelta(minutes=46)
        )
        released_ids = [d["event"]["subject_id"] for d in tick_after[0]["newly_delivered"]]
        assert t_held.id in released_ids
    finally:
        db.close()
        app.dependency_overrides.clear()
