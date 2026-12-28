"""Tests for SRS v1.4 Flow 2 (The Day: FR-DAY-01..22, AC-DAY-01..09) and non-null account_id scoping."""

from __future__ import annotations

import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.tests.auth_helpers import make_authenticated_client
from app.models.day import (
    DayRecord,
    DayResizeProposal,
    EnergyCalibrationLog,
    ProfileField,
)
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import day_service
from app.services.draft_service import confirm_draft, create_draft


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


def _create_confirmed_task(client: TestClient, raw_text: str, *, intensity_class: str | None = None, deadline: str | None = None, estimated_hours: float | None = None) -> dict:
    payload: dict = {"raw_text": raw_text, "source_type": "manual"}
    if intensity_class:
        payload["intensity_class"] = intensity_class
    if deadline:
        payload["deadline"] = deadline
    if estimated_hours is not None:
        payload["estimated_hours"] = estimated_hours
    d = client.post("/api/v1/drafts", json=payload).json()["draft"]
    conf = client.post(f"/api/v1/drafts/{d['id']}/confirm", json={"allow_no_deadline": deadline is None and d["deadline"] is None})
    assert conf.status_code == 200, conf.text
    tid = conf.json()["task_id"]
    tasks = client.get("/api/v1/tasks").json()
    return [t for t in tasks if t["id"] == tid][0]


def test_ac_day_01_ranking_feasibility_vs_urgency_reason_and_weight_change():
    """AC-DAY-01 (FR-DAY-01..04): small due-today beats large due-today on low balance; weight edit reorders."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                today_eod = datetime.datetime.combine(datetime.date.today(), datetime.time(22, 0)).isoformat()
                next_week = (datetime.datetime.now() + datetime.timedelta(days=7)).replace(microsecond=0).isoformat()

                # 1. Due today & large (3h deep_work -> price 30)
                t_large_today = _create_confirmed_task(
                    client, "Write architecture spec", intensity_class="deep_work", deadline=today_eod, estimated_hours=3.0
                )
                # 2. Due today & small (0.5h coordination -> price 3)
                t_small_today = _create_confirmed_task(
                    client, "Reply to advisor email", intensity_class="coordination", deadline=today_eod, estimated_hours=0.5
                )
                # 3. Due in a week & small (0.5h coordination -> price 3)
                t_small_week = _create_confirmed_task(
                    client, "Book dentist appointment", intensity_class="coordination", deadline=next_week, estimated_hours=0.5
                )

                # Set a low daily balance (15) via check-up
                chk = client.post("/api/v1/day/checkup", json={"balance_override": 15, "level": "low", "use_llm": False})
                assert chk.status_code == 200

                day_low = client.get("/api/v1/day/today").json()
                ordered_ids = [t["task_id"] for t in day_low["ranked_tasks"]]
                # Small due today ranks first; large due today cannot fit 15 so ranks below small week
                assert ordered_ids[0] == t_small_today["id"]
                assert ordered_ids.index(t_small_week["id"]) < ordered_ids.index(t_large_today["id"])
                assert day_low["top_reason"]
                assert all(t["rank_reason"] for t in day_low["ranked_tasks"])
                # FR-DAY-03: unknown interest stays unknown (not novel)
                assert all(t["interest_known"] is False for t in day_low["ranked_tasks"])

                # Changing urgency weight changes the order (large due-today rises above small due-in-a-week)
                upd = client.patch("/api/v1/day/weights", json={"urgency": 0.92, "feasibility": 0.04, "effort": 0.04, "interest": 0.0})
                assert upd.status_code == 200
                reordered_ids = [t["task_id"] for t in upd.json()["today"]["ranked_tasks"]]
                assert reordered_ids != ordered_ids
                assert reordered_ids.index(t_large_today["id"]) < reordered_ids.index(t_small_week["id"])
    finally:
        app.dependency_overrides.clear()


def test_ac_day_02_two_three_hour_tasks_different_intensity_prices_no_placeholder_60():
    """AC-DAY-02 (FR-DAY-05, 06, 08, 09): 3h deep_work vs 3h coordination have distinct prices, never fixed 60."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                tomorrow = (datetime.datetime.now() + datetime.timedelta(days=1)).replace(microsecond=0).isoformat()
                t_deep = _create_confirmed_task(
                    client, "Write thesis methodology", intensity_class="deep_work", deadline=tomorrow, estimated_hours=3.0
                )
                t_coord = _create_confirmed_task(
                    client, "Coordinate sprint review with team", intensity_class="coordination", deadline=tomorrow, estimated_hours=3.0
                )

                assert t_deep["energy_price"] != t_coord["energy_price"]
                assert t_deep["energy_price"] > t_coord["energy_price"]
                assert t_deep["energy_price"] != 60 and t_coord["energy_price"] != 60

                today_view = client.get("/api/v1/day/today").json()
                assert today_view["balance_set"] > 0
                assert today_view["arithmetic_preview"] is not None
                prices = {t["task_id"]: t["energy_price"] for t in today_view["ranked_tasks"]}
                assert prices[t_deep["id"]] == t_deep["energy_price"]
                assert prices[t_coord["id"]] == t_coord["energy_price"]
    finally:
        app.dependency_overrides.clear()


def test_ac_day_03_actual_cost_calibration_updates_record_and_raises_next_comparable_price():
    """AC-DAY-03 (FR-DAY-07): task priced at 4 completes at 6 -> records 6 and next comparable task priced > 4."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                tomorrow = (datetime.datetime.now() + datetime.timedelta(days=1)).replace(microsecond=0).isoformat()
                # 1h routine default rate is 4.0 -> energy_price == 4
                t1 = _create_confirmed_task(
                    client, "Tidy workspace", intensity_class="routine", deadline=tomorrow, estimated_hours=1.0
                )
                assert t1["energy_price"] == 4

                # Complete having actually taken 6 units
                comp = client.post(f"/api/v1/day/complete-task/{t1['id']}", json={"actual_cost": 6})
                assert comp.status_code == 200
                body = comp.json()
                assert body["recorded_cost"] == 6
                assert body["calibration"]["actual_cost"] == 6
                assert body["calibration"]["balance_spent"] == 6
                assert body["calibration"]["new_rate"] > body["calibration"]["old_rate"]

                # Verify next 1h routine task is priced strictly above 4
                t2 = _create_confirmed_task(
                    client, "Organize desk drawers", intensity_class="routine", deadline=tomorrow, estimated_hours=1.0
                )
                assert t2["energy_price"] > 4
    finally:
        app.dependency_overrides.clear()


def test_ac_day_04_and_05_checkup_model_on_off_correction_and_low_energy_resize_proposal():
    """AC-DAY-04 (FR-DAY-10, 11, 13) & AC-DAY-05 (FR-DAY-12): model ON/OFF, 2nd check-up accepted, resize proposed not silent."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                today_iso = datetime.datetime.combine(datetime.date.today(), datetime.time(21, 0)).isoformat()
                t1 = _create_confirmed_task(client, "Big design doc", intensity_class="deep_work", deadline=today_iso, estimated_hours=4.0)
                t2 = _create_confirmed_task(client, "Deep refactor", intensity_class="deep_work", deadline=today_iso, estimated_hours=3.0)

                # 1. Check-up with model ON (mocked LLM)
                fake_llm = MagicMock()
                fake_llm.chat.return_value = "Got it, we will keep today gentle."
                fake_ai = MagicMock()
                fake_ai._options.use_llm = True
                fake_ai._llm_client = fake_llm
                with patch("app.api.v1.day.task_service.get_ai_service", return_value=fake_ai):
                    r_on = client.post("/api/v1/day/checkup", json={"answer_text": "Feeling decent, a few good hours", "use_llm": True})
                assert r_on.status_code == 200
                assert r_on.json()["driven_by"] == "model"
                assert r_on.json()["day_record"]["balance_set"] == 70
                assert r_on.json()["is_correction"] is False

                # 2. Second check-up SAME DAY with model OFF & slept badly -> accepted as correction + proposes smaller day
                r_off = client.post("/api/v1/day/checkup", json={"answer_text": "Actually I slept badly, running on nothing", "use_llm": False})
                assert r_off.status_code == 200
                data_off = r_off.json()
                assert data_off["driven_by"] == "scripted"
                assert data_off["is_correction"] is True
                assert data_off["day_record"]["balance_set"] == 35
                prop = data_off["resize_proposal"]
                assert prop is not None and prop["status"] == "pending"
                assert len(prop["proposed_moves"]) >= 1

                # Verify NOTHING moved yet before confirmation (FR-DAY-12 / AC-DAY-05)
                db = SessionLocal()
                today = datetime.date.today()
                dates_before = [b.scheduled_date for b in db.query(SubBlock).filter(SubBlock.task_id.in_([t1["id"], t2["id"]])).all()]
                assert all(d == today for d in dates_before)
                db.close()

                # Confirm proposal -> blocks move to tomorrow
                r_conf = client.post(f"/api/v1/day/checkup/proposals/{prop['id']}/confirm")
                assert r_conf.status_code == 200
                assert r_conf.json()["proposal"]["status"] == "confirmed"
                db = SessionLocal()
                tomorrow = today + datetime.timedelta(days=1)
                dates_after = [b.scheduled_date for b in db.query(SubBlock).filter(SubBlock.task_id.in_([t1["id"], t2["id"]])).all()]
                assert any(d == tomorrow for d in dates_after)
                db.close()

                # Legacy /api/v1/state/log also accepts a second submission as correction (FR-DAY-13)
                assert client.post("/api/v1/state/log", json={"mood_score": 4}).status_code == 200
                assert client.post("/api/v1/state/log", json={"mood_score": 2}).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_ac_day_06_07_08_09_single_day_record_closeout_continue_and_accept():
    """AC-DAY-06, 07, 08, 09 (FR-DAY-14..22): same DayRecord, completed first, continue raises balance, accept moves remainder."""
    SessionLocal = _isolated_client()
    try:
        p1, p2, p3, p4, p5, p6 = _patch_lifespan()
        with p1, p2, p3, p4, p5, p6:
            with make_authenticated_client(app, SessionLocal) as client:
                today_iso = datetime.datetime.combine(datetime.date.today(), datetime.time(21, 0)).isoformat()
                # Create 5 tasks (1 we will complete to spend balance, leaving 4 still open for AC-DAY-07!)
                t_done = _create_confirmed_task(client, "Finish lecture slides", intensity_class="deep_work", deadline=today_iso, estimated_hours=2.0)
                open_tasks = [
                    _create_confirmed_task(client, f"Open task {i}", intensity_class="coordination", deadline=today_iso, estimated_hours=1.0)
                    for i in range(1, 5)
                ]
                # Give open_tasks[0] a partially completed block to verify FR-DAY-19 preserves history!
                t_multi = _create_confirmed_task(client, "Multi-step paper", intensity_class="deep_work", deadline=today_iso, estimated_hours=3.0)
                first_blk_id = t_multi["sub_blocks"][0]["id"]

                # Check-up sets balance to 25
                assert client.post("/api/v1/day/checkup", json={"balance_override": 25, "use_llm": False}).status_code == 200

                # Complete 1 block of t_multi (cost 5) and complete t_done (cost 20) -> 25 spent of 25!
                assert client.post(f"/api/v1/day/complete-block/{first_blk_id}", json={"actual_cost": 5}).status_code == 200
                comp = client.post(f"/api/v1/day/complete-task/{t_done['id']}", json={"actual_cost": 20})
                assert comp.status_code == 200
                assert comp.json()["calibration"]["closeout_should_open"] is True

                # AC-DAY-07: close-out opens with >= 4 tasks still open, completed listed BEFORE remaining
                co = client.get("/api/v1/day/closeout").json()
                assert co["should_open"] is True
                assert co["trigger"] == "balance_spent"
                assert co["sections_order"] == ["completed", "remaining"]
                assert co["sections"][0]["section"] == "completed"
                assert co["sections"][1]["section"] == "remaining"
                assert len(co["completed"]) >= 1
                assert len(co["remaining"]) >= 4
                assert co["can_close"] is True

                # AC-DAY-08: person says they have more energy -> balance rises, day continues, NOT closed
                cont = client.post("/api/v1/day/closeout/continue", json={"extra_energy": 20}).json()
                assert cont["closed"] is False
                assert cont["day_record"]["balance_set"] == 45
                assert cont["day_record"]["closeout_outcome"] == "continued"
                assert client.get("/api/v1/day/today").json()["closeout_should_open"] is False

                # AC-DAY-09 & AC-DAY-06: accept close-out -> moves remaining to tomorrow keeping history, same single DayRecord!
                acc = client.post("/api/v1/day/closeout/accept").json()
                assert acc["closed"] is True
                assert "enough" in acc["message"].lower()
                assert acc["day_record"]["closeout_outcome"] == "accepted"
                assert acc["day_record"]["balance_set"] == 45
                assert acc["day_record"]["balance_spent"] == 25
                assert len(acc["moved"]) >= 4

                # Verify single DayRecord row in DB & completed block history preserved while pending moved to tomorrow
                db = SessionLocal()
                assert db.query(DayRecord).count() == 1
                tomorrow = datetime.date.today() + datetime.timedelta(days=1)
                multi_blocks = db.query(SubBlock).filter(SubBlock.task_id == t_multi["id"]).order_by(SubBlock.sequence).all()
                assert multi_blocks[0].status == "completed"  # history preserved!
                assert all(b.scheduled_date == tomorrow for b in multi_blocks[1:] if b.status == "pending")
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_flow2_tables_strictly_scoped_by_non_null_account_id():
    """FR-ACC-01: every new Flow 2 table carries non-null account_id and isolates accounts."""
    SessionLocal = _isolated_client()
    db = SessionLocal()
    try:
        u1 = User(email="a1@dopapal.app", name="A1", language="en", wake_time_pref=datetime.time(7, 30))
        u2 = User(email="a2@dopapal.app", name="A2", language="en", wake_time_pref=datetime.time(8, 30))
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)

        day_service.submit_checkup(db, account_id=u1.id, user=u1, balance_override=40, use_llm=False)
        day_service.submit_checkup(db, account_id=u2.id, user=u2, balance_override=95, use_llm=False)
        day_service.update_ranking_weights(db, account_id=u1.id, updates={"urgency": 0.9, "feasibility": 0.1, "effort": 0.0, "interest": 0.0})

        d1 = day_service.rank_tasks_for_day(db, account_id=u1.id)
        d2 = day_service.rank_tasks_for_day(db, account_id=u2.id)
        assert d1["balance_set"] == 40
        assert d2["balance_set"] == 95
        assert d1["ranking_weights"]["urgency"] > 0.8
        assert d2["ranking_weights"]["urgency"] == day_service.DEFAULT_RANKING_WEIGHTS["urgency"]

        for rec in db.query(DayRecord).all():
            assert rec.account_id is not None
        for pf in db.query(ProfileField).all():
            assert pf.account_id is not None
    finally:
        db.close()
        app.dependency_overrides.clear()
