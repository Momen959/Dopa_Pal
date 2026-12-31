"""Tests for SRS v1.4 Flow 11 (Settings: FR-SET-01..09, AC-SET-01..04, NFR-ENC-06) and non-null account_id scoping."""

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
from app.models.day import ProfileField
from app.models.integration import IntegrationToken
from app.models.interrupt import FocusModeRecord, NotificationPreference
from app.models.settings import AccountAppearance, AccountSetting
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import interrupt_service, settings_service
from app.services.ai.agent import AgentRunner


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


def test_ac_set_01_no_fake_or_encryption_controls_and_strict_422():
    """AC-SET-01 / FR-SET-01 / FR-SET-03 / NFR-ENC-06:
    Planned controls are disabled with 1-line scope, zero encryption toggle exists,
    and unknown keys (including legacy fake privacy/notification keys) are rejected with 422."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            res = client.get("/api/v1/settings")
            assert res.status_code == 200
            body = res.json()
            assert body["requires_restart"] is False

            planned = body["planned_controls"]
            assert len(planned) >= 1
            for ctrl in planned:
                assert ctrl["state"] == "planned"
                assert ctrl["enabled"] is False
                assert isinstance(ctrl["description"], str) and len(ctrl["description"].strip()) > 10
                # NFR-ENC-06 / UC-SET-03 A1: never display any control named for encryption
                assert "encrypt" not in ctrl["id"].lower()
                assert "encrypt" not in ctrl["label"].lower()

            # FR-SET-03: unknown keys must NEVER be silently discarded
            for bad_payload in (
                {"encrypt_local_cache": True},
                {"share_usage_data": True},
                {"allow_crash_diagnostics": True},
                {"notifications": {"streaks": True}},
                {"notifications": {"daily_digest": True}},
            ):
                r_set = client.patch("/api/v1/settings", json=bad_payload)
                assert r_set.status_code == 422, f"Expected 422 for {bad_payload}, got {r_set.status_code}"
                r_legacy = client.patch("/api/v1/user/settings", json=bad_payload)
                assert r_legacy.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_ac_set_02_notifications_and_theme_persist_across_sessions():
    """AC-SET-02 / FR-SET-02 / FR-SET-03 / FR-SET-05:
    Theme, appearance axes, and the 3 interrupt classes persist to the server with zero silent
    drops, read back identically from a second session, and drive InterruptPolicy."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            patch_payload = {
                "name": "Momen",
                "wake_time_pref": "08:15",
                "language": "ar",
                "theme": "calmed-light",
                "orb_material": "putty",
                "orb_palette": "plum",
                "text_size": "large",
                "reduce_motion": True,
                "notifications": {
                    "checkup": False,
                    "closeout": True,
                    "hard_deadline": True,
                },
            }
            r = client.patch("/api/v1/settings", json=patch_payload)
            assert r.status_code == 200
            data = r.json()
            assert data["requires_restart"] is False
            assert data["name"] == "Momen"
            assert data["language"] == "ar"
            assert data["theme"] == "calmed-light"
            assert data["appearance"]["theme"] == "calmed-light"
            assert data["appearance"]["orb_material"] == "putty"
            assert data["appearance"]["orb_palette"] == "plum"
            assert data["appearance"]["text_size"] == "large"
            assert data["appearance"]["reduce_motion"] is True
            assert data["notifications"] == {
                "checkup": False,
                "closeout": True,
                "hard_deadline": True,
            }

            # Simulate a second device/session reading settings back from the server
            r2 = client.get("/api/v1/settings")
            assert r2.status_code == 200
            second = r2.json()
            assert second["theme"] == "calmed-light"
            assert second["appearance"] == data["appearance"]
            assert second["notifications"] == {
                "checkup": False,
                "closeout": True,
                "hard_deadline": True,
            }

            # Verify /api/v1/user/settings also returns the persisted theme (never silently dropped)
            r_legacy = client.patch("/api/v1/user/settings", json={"theme": "purple-white"})
            assert r_legacy.status_code == 200
            assert r_legacy.json()["theme"] == "purple-white"
            assert client.get("/api/v1/settings").json()["theme"] == "purple-white"

            # Flow 8 §2A #8: old 'paper-v12' is rejected on write, and any legacy DB row migrates on read
            r_old = client.patch("/api/v1/settings", json={"theme": "paper-v12"})
            assert r_old.status_code == 422
            db_mig = SessionLocal()
            try:
                app_row = db_mig.query(AccountAppearance).first()
                app_row.theme_id = "paper-v12"
                db_mig.commit()
            finally:
                db_mig.close()
            r_migrated = client.get("/api/v1/settings")
            assert r_migrated.status_code == 200
            assert r_migrated.json()["theme"] == "purple-white"
            assert r_migrated.json()["appearance"]["theme"] == "purple-white"

        # Verify InterruptPolicy honors `checkup=False` stored in notification_preferences (FR-SET-02)
        db = SessionLocal()
        try:
            user = db.query(User).first()
            eval_res = interrupt_service.evaluate_interrupts(db, user.id, user)
            fired_classes = [
                (e.get("event") or {}).get("interrupt_class")
                for e in eval_res.get("newly_admitted", [])
            ]
            assert "checkup" not in fired_classes
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_set_03_storage_transparency_and_confirmed_storage_move():
    """AC-SET-03 / FR-SET-01 / FR-SET-04 / FR-SET-07 (Flow 7b live storage move):
    Storage page states live location, what leaves device, what is/isn't encrypted, and Orb stance;
    storage move refuses without confirmation (422) and requires acknowledged consequences before writing."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            st = client.get("/api/v1/settings/storage")
            assert st.status_code == 200
            info = st.json()
            assert info["current_mode"] == "server"
            assert info["storage_move_available"] is True
            assert info["storage_move_status"] == "available"
            assert info["database_location"]
            assert len(info["what_leaves_device"]) >= 1
            assert len(info["what_is_encrypted"]) >= 1
            assert len(info["what_is_not_encrypted"]) >= 1
            assert len(info["local_mode_consequences"]) >= 4
            assert "orb_compatibility" in info
            assert "record_counts" in info

            # FR-SET-07: unconfirmed move MUST be refused with 422 and write nothing
            unconf = client.post(
                "/api/v1/settings/storage/move",
                json={"target": "device", "confirm": False, "acknowledged_consequences": True},
            )
            assert unconf.status_code == 422

            # Missing consequences acknowledgement MUST be refused with 422 and write nothing
            unack = client.post(
                "/api/v1/settings/storage/move",
                json={"target": "device", "confirm": True, "acknowledged_consequences": False},
            )
            assert unack.status_code == 422

            db = SessionLocal()
            try:
                assert db.query(AccountSetting).filter(AccountSetting.key == "storage_mode").count() == 0
            finally:
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_ac_set_04_focus_mode_orb_reflection_profile_tone_export_and_deletion():
    """AC-SET-04 / FR-SET-05 / FR-SET-06 / FR-SET-08 / FR-SET-09:
    1) Focus Mode toggled in Settings reflects immediately on Orb state (on AND off).
    2) assistant_tone lives in profile_fields and is read by both Orb and AgentRunner.
    3) Export returns complete JSON without decrypted OAuth secrets.
    4) Deletion preview states will_delete & cannot_delete; wrong phrase refuses; confirmed deletes cleanly."""
    SessionLocal = _isolated_client()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, make_authenticated_client(app, SessionLocal) as client:
            # Ensure default user exists and seed a task + OAuth token row
            init = client.get("/api/v1/settings")
            assert init.status_code == 200
            uid = init.json()["account_id"]

            db = SessionLocal()
            try:
                t = Task(
                    user_id=uid,
                    title="Exportable task",
                    raw_source_text="Exportable task",
                    source_type="manual",
                    deadline=datetime.datetime.now() + datetime.timedelta(days=2),
                    estimated_hours=1.5,
                    energy_price=18,
                    intensity_class="moderate",
                    status="pending",
                    pinch_score=55.0,
                )
                db.add(t)
                db.flush()
                db.add(SubBlock(
                    task_id=t.id,
                    sequence=1,
                    title="Step 1",
                    duration_minutes=45,
                    scheduled_date=datetime.date.today(),
                    status="pending",
                ))
                db.add(IntegrationToken(
                    user_id=uid,
                    provider="google",
                    access_token_enc="SECRET_RAW_TOKEN_SHOULD_NEVER_EXPORT",
                    refresh_token_enc="SECRET_REFRESH_SHOULD_NEVER_EXPORT",
                    expires_at=datetime.datetime.now() + datetime.timedelta(hours=1),
                ))
                db.commit()
            finally:
                db.close()

            # 1) Focus Mode ON -> reflected on /api/v1/orb/state
            fm_on = client.patch("/api/v1/settings", json={"focus_mode": {"on": True, "duration_minutes": 30}})
            assert fm_on.status_code == 200
            assert fm_on.json()["focus_mode"]["on"] is True

            orb_on = client.get("/api/v1/orb/state")
            assert orb_on.status_code == 200
            assert orb_on.json()["focus_mode_active"] is True

            # Focus Mode OFF -> reflected immediately on /api/v1/orb/state (no stale in-memory fallback!)
            fm_off = client.patch("/api/v1/settings", json={"focus_mode": {"on": False}})
            assert fm_off.status_code == 200
            assert fm_off.json()["focus_mode"]["on"] is False

            orb_off = client.get("/api/v1/orb/state")
            assert orb_off.status_code == 200
            assert orb_off.json()["focus_mode_active"] is False

            # 2) assistant_tone stored in profile_fields and read by Orb & AgentRunner (FR-SET-09)
            tone_res = client.patch("/api/v1/settings", json={"assistant_tone": "concise"})
            assert tone_res.status_code == 200
            assert tone_res.json()["profile"]["assistant_tone"] == "concise"

            orb_tone = client.get("/api/v1/orb/state").json()
            assert orb_tone["assistant_tone"] == "concise"

            db = SessionLocal()
            try:
                pf = db.query(ProfileField).filter(
                    ProfileField.account_id == uid,
                    ProfileField.facet == "assistant_tone",
                ).first()
                assert pf is not None
                assert pf.value == "concise"

                user = db.query(User).filter(User.id == uid).first()
                prompt = AgentRunner(ai_service=None)._build_system_prompt(db, user, 60.0, "")
                assert "concise" in prompt.lower()
            finally:
                db.close()

            # 3) Account Export (FR-SET-08) — contains tasks/profile, NEVER decrypted tokens
            exp = client.get("/api/v1/settings/export")
            assert exp.status_code == 200
            exp_body = exp.json()
            assert exp_body["schema_version"] == "dopapal-export-v1.4"
            assert len(exp_body["tasks"]) == 1
            assert exp_body["tasks"][0]["title"] == "Exportable task"
            assert exp_body["connected_services"][0]["provider"] == "google"
            serialized = str(exp_body)
            assert "SECRET_RAW_TOKEN_SHOULD_NEVER_EXPORT" not in serialized
            assert "SECRET_REFRESH_SHOULD_NEVER_EXPORT" not in serialized

            # 4) Account Deletion Preview & Confirmed Deletion (FR-SET-08)
            prev = client.get("/api/v1/settings/deletion-preview")
            assert prev.status_code == 200
            prev_body = prev.json()
            assert prev_body["will_delete"]["counts"]["tasks"] == 1
            assert prev_body["will_delete"]["counts"]["sub_blocks"] == 1
            assert len(prev_body["cannot_delete"]) >= 2

            # Refusal on missing confirm or wrong phrase
            bad_del = client.post(
                "/api/v1/settings/delete-account",
                json={"confirm": True, "confirmation_phrase": "delete"},
            )
            assert bad_del.status_code == 400
            bad_del2 = client.post(
                "/api/v1/settings/delete-account",
                json={"confirm": False, "confirmation_phrase": "DELETE MY ACCOUNT"},
            )
            assert bad_del2.status_code == 400

            # Confirmed deletion wipes user + all account-owned rows atomically
            ok_del = client.post(
                "/api/v1/settings/delete-account",
                json={"confirm": True, "confirmation_phrase": "DELETE MY ACCOUNT"},
            )
            assert ok_del.status_code == 200
            ok_body = ok_del.json()
            assert ok_body["deleted"] is True
            assert ok_body["deleted_account_id"] == uid
            assert len(ok_body["cannot_delete"]) >= 2

            db = SessionLocal()
            try:
                assert db.query(User).filter(User.id == uid).count() == 0
                assert db.query(Task).filter(Task.user_id == uid).count() == 0
                assert db.query(SubBlock).count() == 0
                assert db.query(AccountAppearance).filter(AccountAppearance.account_id == uid).count() == 0
                assert db.query(ProfileField).filter(ProfileField.account_id == uid).count() == 0
                assert db.query(IntegrationToken).filter(IntegrationToken.user_id == uid).count() == 0
            finally:
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_flow11_non_null_account_id_and_db_check_constraints():
    """FR-ACC-01 & ERD v1.4 Tables 23 & 26:
    account_id is NOT NULL on account_settings & account_appearances, DB CHECK constraints
    reject invalid appearance values, and accounts remain strictly isolated."""
    assert AccountSetting.__table__.c.account_id.nullable is False
    assert AccountAppearance.__table__.c.account_id.nullable is False

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    try:
        u1 = User(email="a@example.com", name="A", language="en", wake_time_pref=datetime.time(8, 0))
        u2 = User(email="b@example.com", name="B", language="ar", wake_time_pref=datetime.time(9, 0))
        db.add_all([u1, u2])
        db.commit()

        # Account isolation check
        settings_service.update_settings(db, u1, {"theme": "calmed-light", "orb_material": "jelly"})
        settings_service.update_settings(db, u2, {"theme": "default", "orb_material": "putty"})
        assert settings_service.get_full_settings(db, u1)["appearance"]["orb_material"] == "jelly"
        assert settings_service.get_full_settings(db, u2)["appearance"]["orb_material"] == "putty"

        # DB CHECK constraint rejects invalid material directly at storage layer
        bad = AccountAppearance(
            account_id=u1.id + 99,
            theme_id="purple-white",
            material="chrome_neon",
            palette="amber",
            text_size="standard",
            reduce_motion=False,
        )
        db.add(bad)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()
