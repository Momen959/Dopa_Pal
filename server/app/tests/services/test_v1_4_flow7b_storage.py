"""Flow 7b (Part 1 — Storage) verification suite (SRS v1.4).

Covers:
- FR-ACC-05 / AC-ACC-03: Storage choice consequences stated & acknowledged before choosing local mode;
  stateless server-side assistant/check-up/draft compute in local mode; explicit Focus Orb local-mode stance.
- FR-ACC-06, 07, 09 / NFR-ENC-03 / AC-ACC-04: Local-mode day leaves ZERO person-data rows in server DB;
  device DB encrypted at rest with AES-256-GCM + OS PlatformKeystore; removing the key causes hard refusal
  with zero plaintext fallback; unencrypted SQLite fallback refused.
- FR-ACC-08, 13 / FR-SET-04, 07 / AC-ACC-05 / AC-SET-03: Verified copy -> verify -> flip -> purge move in
  both directions (including multi-tenant PostgreSQL-safe PK remapping), pre-flip failure & insufficient space
  refusal leaving source untouched, portable export importing cleanly on a brand-new device, AND real OS
  `subprocess.Popen.kill()` crash mid-move + startup recovery.
- FR-ACC-11, FR-ACC-12 & cross-account 404 isolation on storage move journals.
"""

from __future__ import annotations

import base64
import datetime
import json
import logging
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.local_device.encrypted_store import (
    InsufficientDeviceSpaceError,
    LocalEncryptedStore,
    LocalKeyMissingError,
    LocalStoreDecryptionError,
    LocalStoreError,
)
from app.local_device.move_orchestrator import (
    MoveOrchestrationError,
    move_device_to_server,
    move_server_to_device,
    recover_local_move_on_startup,
)
from app.local_device.platform_keystore import PlatformKeystore
from app.main import app
from app.models.day import DayRecord, ProfileField
from app.models.memory import ChatHistoryMessage, TaskDraft
from app.models.settings import AccountAppearance
from app.models.storage import StorageMoveJournal
from app.models.task import SubBlock, Task
from app.models import integration as _m_int, auth as _m_auth, orb as _m_orb
from app.models.user import User
from app.services import auth_service, storage_service
from app.services.storage_manifest import (
    PERSON_DATA_TABLES,
    compute_dataset_verification,
    count_server_person_data,
    extract_server_person_data,
)
def _register_and_get_headers(client: TestClient, *, email: str, password: str = "StrongPass123!"):
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "name": email.split("@")[0]},
    )
    assert resp.status_code == 201, f"Register failed: {resp.status_code} {resp.text}"
    body = resp.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["account"]


@pytest.fixture
def env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    auth_service.login_throttle.reset()
    client = TestClient(app)
    yield client, TestingSession, engine
    app.dependency_overrides.clear()
    engine.dispose()


def _seed_local_day(store: LocalEncryptedStore, account_id: int) -> dict[str, int]:
    """Populate a realistic local day's actions inside the encrypted device SQLite store."""
    today = datetime.date.today()

    def _mutate(db):
        t1 = Task(
            user_id=account_id,
            title="Secret ADHD Thesis Chapter 4",
            source_type="manual",
            interest_tag="challenge",
            status="pending",
            estimated_hours=2.0,
            energy_price=48,
            intensity_class="deep_work",
            deadline=datetime.datetime.now() + datetime.timedelta(days=2),
            hard_deadline=True,
        )
        t2 = Task(
            user_id=account_id,
            title="Private Therapy Reflection Notes",
            source_type="manual",
            interest_tag="novelty",
            status="pending",
            estimated_hours=1.0,
            energy_price=10,
            intensity_class="light",
        )
        db.add_all([t1, t2])
        db.flush()

        b1 = SubBlock(
            task_id=t1.id,
            sequence=1,
            title="Outline thesis methods",
            duration_minutes=45,
            scheduled_date=today,
            status="completed",
            actual_cost=24,
        )
        b2 = SubBlock(
            task_id=t1.id,
            sequence=2,
            title="Write results table",
            duration_minutes=45,
            scheduled_date=today,
            status="pending",
        )
        b3 = SubBlock(
            task_id=t2.id,
            sequence=1,
            title="Journal 15m reflection",
            duration_minutes=30,
            scheduled_date=today,
            status="pending",
        )
        db.add_all([b1, b2, b3])

        chat_msg = ChatHistoryMessage(
            user_id=account_id,
            role="user",
            content="Remember to submit thesis ethics addendum",
        )
        db.add(chat_msg)
        db.flush()

        draft = TaskDraft(
            id=str(uuid.uuid4()),
            user_id=account_id,
            source_type="chat",
            source_message_id=chat_msg.id,
            title="Submit thesis ethics addendum",
            estimated_hours=0.5,
            status="draft",
            created_task_id=t1.id,
        )
        day_rec = DayRecord(
            account_id=account_id,
            day=today,
            balance_set=65,
            balance_spent=24,
            checkup_answers={"answer": "Slept 6 hours, feeling steady", "level": "medium"},
            checkup_status="done",
        )
        prof_tone = ProfileField(
            account_id=account_id,
            facet="assistant_tone",
            value={"tone": "direct"},
            source="edit",
        )
        appearance = AccountAppearance(
            account_id=account_id,
            theme_id="purple-white",
            material="jelly",
            palette="sage",
            text_size="large",
            reduce_motion=True,
        )
        db.add_all([draft, day_rec, prof_tone, appearance])
        return {"t1": t1.id, "t2": t2.id}

    return store.open_session_and_mutate(_mutate)


# ── AC-ACC-03 / FR-ACC-05 / FR-ACC-06 / FR-SET-04 / AC-SET-03 ───────────


def test_ac_acc_03_storage_choice_requires_consequences_and_local_compute_works(env):
    client, SessionLocal, _ = env
    headers, user_info = _register_and_get_headers(client, email="ac_acc_03@dopapal.test")
    assert user_info["storage_mode_chosen"] is False

    # FR-SET-04 / AC-SET-03: transparency view states consequences, what leaves device, what is encrypted
    ov = client.get("/api/v1/storage/overview", headers=headers)
    assert ov.status_code == 200
    ov_data = ov.json()
    assert len(ov_data["local_mode_consequences"]) >= 5
    joined_conseq = " ".join(ov_data["local_mode_consequences"]).lower()
    assert "one device" in joined_conseq
    assert "cannot restore" in joined_conseq or "only recovery" in joined_conseq
    assert "assistant" in joined_conseq and "audio lab" in joined_conseq
    assert "focus orb" in joined_conseq
    assert "what_leaves_device" in ov_data and "what_is_encrypted" in ov_data
    assert ov_data["where_data_lives"]

    # AC-ACC-03: choosing local WITHOUT acknowledging consequences is rejected (422)
    bad_choice = client.post(
        "/api/v1/storage/choice",
        headers=headers,
        json={"storage_mode": "device", "acknowledged_consequences": False},
    )
    assert bad_choice.status_code == 422

    # Choosing local WITH acknowledgement succeeds
    good_choice = client.post(
        "/api/v1/storage/choice",
        headers=headers,
        json={"storage_mode": "device", "acknowledged_consequences": True},
    )
    assert good_choice.status_code == 200
    assert good_choice.json()["storage_mode"] == "device"
    assert good_choice.json()["storage_mode_chosen"] is True

    # FR-ACC-06 / NFR-PRIV-05: stateless server compute works in local mode and persists ZERO rows
    r_draft = client.post(
        "/api/v1/local-compute/parse-draft",
        headers=headers,
        json={"raw_text": "Finish chemistry lab report 2h tomorrow", "source_type": "manual"},
    )
    assert r_draft.status_code == 200
    assert r_draft.json()["persisted_on_server"] is False
    assert r_draft.json()["draft"]["title"]

    r_checkup = client.post(
        "/api/v1/local-compute/checkup",
        headers=headers,
        json={"answer_text": "Feeling decent today", "level": "medium", "open_tasks": []},
    )
    assert r_checkup.status_code == 200
    assert r_checkup.json()["persisted_on_server"] is False
    assert r_checkup.json()["balance_set"] >= 10

    r_rank = client.post(
        "/api/v1/local-compute/rank-day",
        headers=headers,
        json={
            "balance_remaining": 60,
            "tasks": [
                {"id": 1, "title": "Lab report", "priority": "high", "energy_price": 20},
                {"id": 2, "title": "Laundry", "priority": "low", "energy_price": 8},
            ],
        },
    )
    assert r_rank.status_code == 200
    assert r_rank.json()["persisted_on_server"] is False
    assert len(r_rank.json()["ranked"]) == 2

    r_ast = client.post(
        "/api/v1/local-compute/assistant",
        headers=headers,
        json={"message": "What is my day plan?", "language": "en", "day_summary": {"balance_remaining": 40}},
    )
    assert r_ast.status_code == 200
    assert r_ast.json()["persisted_on_server"] is False
    assert r_ast.json()["reply"]

    # Focus Orb local-mode stance explicitly surfaced in /orb/state and enforced on mutations
    orb_state = client.get("/api/v1/orb/state", headers=headers)
    assert orb_state.status_code == 200
    assert orb_state.json()["storage_mode"] == "device"
    assert orb_state.json()["orb_data_access"] == "unavailable_in_local_mode"
    assert "cannot reach or modify" in orb_state.json()["orb_local_mode_notice"].lower()

    orb_start = client.post("/api/v1/orb/session/start", headers=headers, json={})
    assert orb_start.status_code == 409
    assert "local storage mode" in orb_start.json()["detail"].lower()

    # Zero person-data rows exist on server after all stateless compute calls
    with SessionLocal() as db:
        counts = count_server_person_data(db, user_info["account_id"])
        assert all(c == 0 for c in counts.values()), f"Expected zero server person-data rows, got {counts}"


# ── AC-ACC-04 / FR-ACC-07 / FR-ACC-09 / NFR-ENC-03 ──────────────────────


def test_ac_acc_04_local_mode_day_leaves_zero_server_rows_and_refuses_open_without_key(env, tmp_path):
    client, SessionLocal, _ = env
    headers, user_info = _register_and_get_headers(client, email="ac_acc_04@dopapal.test")
    account_id = user_info["account_id"]

    # Choose local storage mode
    res = client.post(
        "/api/v1/storage/choice",
        headers=headers,
        json={"storage_mode": "device", "acknowledged_consequences": True},
    )
    assert res.status_code == 200

    # Initialize real OS-keystore-backed AES-256-GCM local database
    keystore = PlatformKeystore(keystore_dir=tmp_path / "dpapi_keystore")
    local_store = LocalEncryptedStore(account_id, store_dir=tmp_path / "local_stores", keystore=keystore)
    init_info = local_store.initialize_empty()
    assert init_info["cipher"] == "AES-256-GCM"

    # Carry out a full day's actions locally + call server stateless compute & GET settings
    _seed_local_day(local_store, account_id)
    assert client.post(
        "/api/v1/local-compute/checkup",
        headers=headers,
        json={"level": "medium", "answer_text": "Ready to focus"},
    ).status_code == 200
    assert client.get("/api/v1/settings", headers=headers).status_code == 200
    assert client.get("/api/v1/storage/overview", headers=headers).status_code == 200

    # Server refuses direct server-persisting person-data writes while in local mode
    assert client.post(
        "/api/v1/tasks/create",
        headers=headers,
        json={"title": "Should not land on server"},
    ).status_code == 409

    # AC-ACC-04 PART 1: inspect server database — ZERO rows across ALL 29 person-data tables!
    with SessionLocal() as db:
        server_counts = count_server_person_data(db, account_id)
        non_zero = {k: v for k, v in server_counts.items() if v != 0}
        assert non_zero == {}, f"AC-ACC-04 VIOLATION: server DB holds person data in local mode: {non_zero}"
        # Server-only account row still exists
        assert db.query(User).filter(User.id == account_id).first().storage_mode == "device"

    # AC-ACC-04 PART 2: raw `.dpdb` on disk is AES-256-GCM ciphertext (NOT SQLite, zero plaintext titles)
    raw_disk_bytes = local_store.db_path.read_bytes()
    assert raw_disk_bytes.startswith(b"DPDBENC1")
    assert not raw_disk_bytes.startswith(b"SQLite format 3")
    assert b"Secret ADHD Thesis Chapter 4" not in raw_disk_bytes
    assert b"Private Therapy Reflection Notes" not in raw_disk_bytes
    assert b"Slept 6 hours" not in raw_disk_bytes

    # Direct sqlite3 open fails on encrypted `.dpdb`
    with pytest.raises(sqlite3.DatabaseError):
        c = sqlite3.connect(str(local_store.db_path))
        try:
            c.execute("SELECT name FROM sqlite_master").fetchall()
        finally:
            c.close()

    # AC-ACC-04 PART 3: REMOVE key from OS platform keystore -> HARD REFUSAL, ZERO plaintext fallback!
    assert keystore.delete_key(account_id) is True
    with pytest.raises(LocalKeyMissingError):
        local_store.read_all_person_data()

    # Also prove that placing an unencrypted plaintext SQLite file at `.dpdb` is HARD-REFUSED
    plain_path = tmp_path / "local_stores" / "account_777.dpdb"
    plain_path.parent.mkdir(parents=True, exist_ok=True)
    plain_conn = sqlite3.connect(str(plain_path))
    plain_conn.execute("CREATE TABLE t (x INT)")
    plain_conn.commit()
    plain_conn.close()
    keystore.get_or_create_key(777)
    plain_store = LocalEncryptedStore(777, store_dir=tmp_path / "local_stores", keystore=keystore)
    with pytest.raises(LocalStoreDecryptionError):
        plain_store.read_all_person_data()


# ── AC-ACC-05 / FR-ACC-08 / FR-ACC-13: Device -> Server Move & Clean-Device Import ──


def test_ac_acc_05_move_local_to_server_verifies_before_purge_and_premove_export_imports_on_clean_device(
    env, tmp_path, caplog
):
    client, SessionLocal, _ = env

    # Seed Account A on server FIRST (owns tasks.id=1..2, sub_blocks.id=1..2) to prove zero PK collision!
    headers_a, user_a = _register_and_get_headers(client, email="existing_server_owner@dopapal.test")
    with SessionLocal() as db:
        ta = Task(user_id=user_a["account_id"], title="Account A Existing Task", source_type="manual", estimated_hours=1.0, status="pending")
        db.add(ta)
        db.flush()
        db.add(SubBlock(task_id=ta.id, sequence=1, title="Account A Block", duration_minutes=30, scheduled_date=datetime.date.today()))
        db.commit()

    # Register Account B and choose local mode
    headers_b, user_b = _register_and_get_headers(client, email="ac_acc_05_mover@dopapal.test")
    account_b_id = user_b["account_id"]
    assert client.post(
        "/api/v1/storage/choice",
        headers=headers_b,
        json={"storage_mode": "device", "acknowledged_consequences": True},
    ).status_code == 200

    keystore = PlatformKeystore(keystore_dir=tmp_path / "dpapi_ks_b")
    local_store = LocalEncryptedStore(account_b_id, store_dir=tmp_path / "stores_b", keystore=keystore)
    local_store.initialize_empty()
    _seed_local_day(local_store, account_b_id)

    # Capture raw key canary (hex + b64) to prove it NEVER appears in logs, exports, or HTTP responses!
    raw_key = keystore.retrieve_key(account_b_id)
    key_hex = raw_key.hex()
    key_b64 = base64.b64encode(raw_key).decode("ascii")

    # Pre-move portable export (FR-ACC-13 / AC-ACC-05)
    pre_move_export = local_store.export_portable_bundle(account_email=user_b["email"])
    export_json_text = json.dumps(pre_move_export)
    assert key_hex not in export_json_text
    assert key_b64 not in export_json_text
    assert pre_move_export["counts"]["tasks"] == 2
    assert pre_move_export["counts"]["sub_blocks"] == 3
    assert pre_move_export["counts"]["day_records"] == 1
    assert pre_move_export["counts"]["profile_fields"] == 1

    # Track ordering invariant via phase_hook: device copy MUST STILL EXIST after flip, BEFORE purge!
    observed_at_flip: dict[str, object] = {}

    def _inspect_phase(phase: str, payload: dict):
        if phase == "after_flip_before_device_purge":
            observed_at_flip["db_exists_before_purge"] = local_store.db_path.exists()
            observed_at_flip["server_mode"] = payload["storage_mode"]
            observed_at_flip["journal_state"] = payload["move"]["state"]
            observed_at_flip["verified"] = payload["verified"]

    with caplog.at_level(logging.DEBUG):
        move_result = move_device_to_server(
            local_store=local_store,
            http_client=client,
            auth_headers=headers_b,
            phase_hook=_inspect_phase,
        )

    # Verify strict copy -> verify -> flip -> purge ordering!
    assert observed_at_flip["db_exists_before_purge"] is True
    assert observed_at_flip["server_mode"] == "server"
    assert observed_at_flip["journal_state"] == "flipped"
    assert observed_at_flip["verified"] is True

    assert move_result["completed"] is True
    assert move_result["storage_mode"] == "server"
    assert move_result["move"]["state"] == "completed"
    assert move_result["move"]["verified_at"] is not None
    assert move_result["move"]["flipped_at"] is not None
    assert move_result["move"]["purged_at"] is not None
    assert move_result["device_purge"]["deleted_device_db"] is True
    assert move_result["device_purge"]["deleted_keystore_key"] is True
    assert not local_store.db_path.exists()

    # Verify server holds exact row counts AND bit-for-bit matching per-table SHA-256 checksums
    with SessionLocal() as db:
        srv_tables = extract_server_person_data(db, account_b_id)
        srv_counts, srv_checksums, srv_sha = compute_dataset_verification(srv_tables)
        assert srv_counts == pre_move_export["counts"]
        assert srv_checksums == pre_move_export["checksums"]
        assert srv_sha == pre_move_export["sha256"]
        # Existing Account A's data untouched!
        assert db.query(Task).filter(Task.user_id == user_a["account_id"]).count() == 1
        assert db.query(SubBlock).join(Task).filter(Task.user_id == user_a["account_id"]).count() == 1

    # Key canary check: ZERO occurrences of encryption key in any log record or move response!
    all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert key_hex not in all_logs and key_b64 not in all_logs
    assert key_hex not in json.dumps(move_result) and key_b64 not in json.dumps(move_result)

    # AC-ACC-05 PART 2: import pre-move export onto a BRAND-NEW CLEAN DEVICE with a new account ID & key
    clean_ks = PlatformKeystore(keystore_dir=tmp_path / "clean_device_ks")
    clean_store = LocalEncryptedStore(9999, store_dir=tmp_path / "clean_device_stores", keystore=clean_ks)
    import_res = clean_store.import_portable_bundle(pre_move_export)
    assert import_res["imported"] is True
    assert import_res["counts"] == pre_move_export["counts"]
    assert import_res["checksums"] == pre_move_export["checksums"]
    assert import_res["bundle_sha256"] == pre_move_export["sha256"]

    # Verify tampered export is REFUSED on import
    tampered = json.loads(json.dumps(pre_move_export))
    tampered["tables"]["tasks"][0]["title"] = "CORRUPTED TITLE"
    clean_store_2 = LocalEncryptedStore(9998, store_dir=tmp_path / "clean_device_stores_2", keystore=clean_ks)
    with pytest.raises(LocalStoreError, match="checksum mismatch"):
        clean_store_2.import_portable_bundle(tampered)
    assert not clean_store_2.exists()


# ── Pre-Flip Failure Rollback, Insufficient Space (507) & Server -> Device Move ──


def test_move_server_to_device_and_failure_before_flip_and_insufficient_space(env, tmp_path):
    client, SessionLocal, _ = env
    headers, user_info = _register_and_get_headers(client, email="move_both_ways@dopapal.test")
    account_id = user_info["account_id"]

    # Seed server tasks + sub_blocks + profile_field
    with SessionLocal() as db:
        t = Task(user_id=account_id, title="Server Task Alpha", source_type="manual", estimated_hours=1.0, status="pending")
        db.add(t)
        db.flush()
        db.add(SubBlock(task_id=t.id, sequence=1, title="Block 1", duration_minutes=30, scheduled_date=datetime.date.today()))
        db.add(ProfileField(account_id=account_id, facet="assistant_tone", value={"tone": "warm"}, source="edit"))
        db.commit()

    # 1. Insufficient device space -> HTTP 507 BEFORE starting (0 journals, 0 rows touched)
    r_space = client.post(
        "/api/v1/storage/move/server-to-device/start",
        headers=headers,
        json={"confirm": True, "acknowledged_consequences": True, "available_device_bytes": 512},
    )
    assert r_space.status_code == 507
    with SessionLocal() as db:
        assert db.query(StorageMoveJournal).filter(StorageMoveJournal.account_id == account_id).count() == 0
        assert db.query(Task).filter(Task.user_id == account_id).count() == 1

    # 2. Forced verification failure BEFORE flip (server -> device): 409, rolled_back, ZERO rows deleted!
    r_start = client.post(
        "/api/v1/storage/move/server-to-device/start",
        headers=headers,
        json={"confirm": True, "acknowledged_consequences": True, "available_device_bytes": 500_000_000},
    )
    assert r_start.status_code == 200
    move_id = r_start.json()["move_id"]
    bad_checksums = dict(r_start.json()["source_checksums"])
    bad_checksums["tasks"] = "0" * 64  # Forced mismatch!
    r_commit = client.post(
        f"/api/v1/storage/move/{move_id}/commit-server-to-device",
        headers=headers,
        json={"dest_counts": r_start.json()["source_counts"], "dest_checksums": bad_checksums},
    )
    assert r_commit.status_code == 409
    with SessionLocal() as db:
        u = db.query(User).filter(User.id == account_id).first()
        j = db.query(StorageMoveJournal).filter(StorageMoveJournal.move_id == move_id).first()
        assert u.storage_mode == "server"
        assert j.state == "rolled_back"
        assert db.query(Task).filter(Task.user_id == account_id).count() == 1
        assert db.query(SubBlock).join(Task).filter(Task.user_id == account_id).count() == 1

    # 3. Happy-path `server -> device` move: copies to AES-256-GCM `.dpdb`, verifies, flips, purges server!
    ks = PlatformKeystore(keystore_dir=tmp_path / "ks_s2d")
    local_store = LocalEncryptedStore(account_id, store_dir=tmp_path / "stores_s2d", keystore=ks)
    res_s2d = move_server_to_device(
        local_store=local_store,
        http_client=client,
        auth_headers=headers,
        acknowledged_consequences=True,
    )
    assert res_s2d["storage_mode"] == "device"
    assert res_s2d["verified"] is True
    assert res_s2d["move"]["state"] == "completed"
    with SessionLocal() as db:
        assert all(c == 0 for c in count_server_person_data(db, account_id).values())
    loc_counts, loc_checksums, _ = local_store.verify_dataset()
    assert loc_counts["tasks"] == 1
    assert loc_counts["sub_blocks"] == 1

    # 4. Insufficient server space on `device -> server` -> 507, local `.dpdb` untouched!
    with pytest.raises(InsufficientDeviceSpaceError):
        move_device_to_server(
            local_store=local_store,
            http_client=client,
            auth_headers=headers,
            available_server_bytes=256,
        )
    assert local_store.exists()

    # 5. Forced verification mismatch BEFORE flip on `device -> server` -> 409, partial server purged, local intact!
    tables = local_store.read_all_person_data()
    bad_src_checksums = dict(loc_checksums)
    bad_src_checksums["tasks"] = "f" * 64
    r_bad_d2s = client.post(
        "/api/v1/storage/move/device-to-server/start",
        headers=headers,
        json={
            "confirm": True,
            "source_counts": loc_counts,
            "source_checksums": bad_src_checksums,
            "tables": tables,
        },
    )
    assert r_bad_d2s.status_code == 409
    with SessionLocal() as db:
        assert db.query(User).filter(User.id == account_id).first().storage_mode == "device"
        assert all(c == 0 for c in count_server_person_data(db, account_id).values())
    assert local_store.exists()
    assert local_store.verify_dataset()[0]["tasks"] == 1


# ── Real OS Subprocess Kill Mid-Move + Startup Recovery ──────────────────


def test_real_subprocess_kill_mid_move_and_startup_recovery(tmp_path):
    """Kill a real child OS process (`proc.kill()`) mid-move BEFORE flip, restart, and prove
    the account is whole, mode is unchanged, partial destination is purged, and local DB is intact.
    Also prove a post-flip crash finishes purging on restart.
    """
    server_db_path = tmp_path / "crash_server.db"
    server_db_url = f"sqlite:///{server_db_path.as_posix()}"
    engine = create_engine(server_db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Create local-mode account on file-backed server DB + encrypted local store
    with SessionLocal() as db:
        user = User(
            name="Crash Proof User",
            email="crash_proof@dopapal.test",
            wake_time_pref=datetime.time(7, 30),
            storage_mode="device",
            storage_mode_chosen_at=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        account_id = user.id

    ks_dir = tmp_path / "crash_ks"
    store_dir = tmp_path / "crash_stores"
    ks = PlatformKeystore(keystore_dir=ks_dir)
    local_store = LocalEncryptedStore(account_id, store_dir=store_dir, keystore=ks)
    local_store.initialize_empty()
    _seed_local_day(local_store, account_id)
    before_counts, before_checksums, before_sha = local_store.verify_dataset()

    # Spawn a REAL child OS Python process that runs `device -> server` up to `copied` (BEFORE flip)
    # and then blocks so the parent kills it abruptly with `proc.kill()` (`TerminateProcess`/`SIGKILL`).
    worker_code = f"""
import sys, time
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.models import integration as _m_int, auth as _m_auth, orb as _m_orb
from app.models.user import User
from app.local_device.platform_keystore import PlatformKeystore
from app.local_device.encrypted_store import LocalEncryptedStore
from app.services import storage_service
from app.services.storage_manifest import compute_dataset_verification

engine = create_engine({server_db_url!r}, connect_args={{"check_same_thread": False}})
Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
ks = PlatformKeystore(keystore_dir=Path({str(ks_dir)!r}))
store = LocalEncryptedStore({account_id}, store_dir=Path({str(store_dir)!r}), keystore=ks)
tables = store.read_all_person_data()
counts, checksums, _ = compute_dataset_verification(tables)

def hook(phase, journal):
    if phase == "copied":
        store.write_local_journal({{"move_id": journal.move_id, "direction": "device_to_server", "state": "copied"}})
        print("REACHED_COPIED_BEFORE_FLIP", flush=True)
        time.sleep(60)  # Wait to be hard-killed mid-move!

with Session() as db:
    user = db.query(User).filter(User.id == {account_id}).first()
    storage_service.execute_move_device_to_server_copy_verify_flip(
        db,
        user,
        confirm=True,
        source_counts=counts,
        source_checksums=checksums,
        tables=tables,
        phase_hook=hook,
    )
"""
    server_root = str(Path(__file__).resolve().parents[3])
    proc_env = dict(os.environ)
    proc_env["PYTHONPATH"] = server_root
    proc = subprocess.Popen(
        [sys.executable, "-c", worker_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=proc_env,
    )
    try:
        line = proc.stdout.readline().strip()
        assert line == "REACHED_COPIED_BEFORE_FLIP", f"Child failed before reaching copied phase: {proc.stderr.read()}"
        # HARD KILL THE PROCESS MID-MOVE!
        proc.kill()
        exit_code = proc.wait(timeout=10)
        assert exit_code != 0
    finally:
        if proc.poll() is None:
            proc.kill()

    # Verify crashed mid-move state BEFORE recovery: server has partial rows & journal='copied', mode='device'
    with SessionLocal() as db:
        j_mid = db.query(StorageMoveJournal).filter(StorageMoveJournal.account_id == account_id).first()
        assert j_mid is not None and j_mid.state == "copied"
        assert db.query(Task).filter(Task.user_id == account_id).count() == 2
        assert db.query(User).filter(User.id == account_id).first().storage_mode == "device"

    # SIMULATE RESTART: run startup recovery on BOTH server and device!
    with SessionLocal() as db:
        srv_outcomes = storage_service.recover_interrupted_storage_moves(db)
        assert len(srv_outcomes) == 1
        assert srv_outcomes[0]["action"] == "rolled_back_pre_flip"
        assert srv_outcomes[0]["purged_partial_server_counts"]["tasks"] == 2

        # Server must now have ZERO stray person-data rows, mode unchanged ('device'), journal='rolled_back'
        assert all(c == 0 for c in count_server_person_data(db, account_id).values())
        assert db.query(User).filter(User.id == account_id).first().storage_mode == "device"
        j_after = db.query(StorageMoveJournal).filter(StorageMoveJournal.account_id == account_id).first()
        assert j_after.state == "rolled_back"

    loc_recovery = recover_local_move_on_startup(local_store=local_store)
    assert loc_recovery["recovered"] is True
    assert loc_recovery["action"] == "rolled_back_pre_flip"

    # Local encrypted store is 100% WHOLE with identical counts & SHA-256!
    after_counts, after_checksums, after_sha = local_store.verify_dataset()
    assert after_counts == before_counts
    assert after_checksums == before_checksums
    assert after_sha == before_sha

    # ALSO verify post-flip crash recovery (`server_to_device` crashed after `flipped` BEFORE server purge)
    with SessionLocal() as db:
        u2 = User(
            name="Post Flip Crash",
            email="postflip@dopapal.test",
            wake_time_pref=datetime.time(7, 30),
            storage_mode="server",
        )
        db.add(u2)
        db.commit()
        db.refresh(u2)
        db.add(Task(user_id=u2.id, title="Stale server copy after flip", source_type="manual", estimated_hours=0.5, status="pending"))
        db.commit()
        start_s2d = storage_service.start_move_server_to_device(
            db, u2, confirm=True, acknowledged_consequences=True, available_device_bytes=500_000_000
        )

        class _SimulatedCrashAfterFlip(RuntimeError):
            pass

        def _crash_after_flip(_journal):
            raise _SimulatedCrashAfterFlip("Simulated kill after flip before server purge")

        with pytest.raises(_SimulatedCrashAfterFlip):
            storage_service.commit_move_server_to_device(
                db,
                u2,
                move_id=start_s2d["move_id"],
                dest_counts=start_s2d["source_counts"],
                dest_checksums=start_s2d["source_checksums"],
                after_flip_hook=_crash_after_flip,
            )

        # Flip committed, server purge did NOT run yet
        assert db.query(User).filter(User.id == u2.id).first().storage_mode == "device"
        assert db.query(Task).filter(Task.user_id == u2.id).count() == 1
        assert (
            db.query(StorageMoveJournal)
            .filter(StorageMoveJournal.move_id == start_s2d["move_id"])
            .first()
            .state
            == "flipped"
        )

        # Next startup finishes purging server rows and settles journal to `completed`
        post_outcomes = storage_service.recover_interrupted_storage_moves(db)
        assert any(o["action"] == "completed_post_flip_server_purge" for o in post_outcomes)
        assert db.query(Task).filter(Task.user_id == u2.id).count() == 0
        assert (
            db.query(StorageMoveJournal)
            .filter(StorageMoveJournal.move_id == start_s2d["move_id"])
            .first()
            .state
            == "completed"
        )

    engine.dispose()


# ── FR-ACC-11, FR-ACC-12 & Cross-Account 404 Isolation ───────────────────


def test_fr_acc_11_12_and_cross_account_404_isolation(env):
    client, _, _ = env
    headers_a, user_a = _register_and_get_headers(client, email="owner_a_7b@dopapal.test")
    headers_b, _user_b = _register_and_get_headers(client, email="other_b_7b@dopapal.test")

    # Start a move for Account A -> Account B MUST get 404 (never 403!) on every move action endpoint
    r_start = client.post(
        "/api/v1/storage/move/server-to-device/start",
        headers=headers_a,
        json={"confirm": True, "acknowledged_consequences": True, "available_device_bytes": 500_000_000},
    )
    assert r_start.status_code == 200
    move_id_a = r_start.json()["move_id"]

    assert client.post(
        f"/api/v1/storage/move/{move_id_a}/abort",
        headers=headers_b,
        json={"reason": "cross account probe"},
    ).status_code == 404
    assert client.post(
        f"/api/v1/storage/move/{move_id_a}/commit-server-to-device",
        headers=headers_b,
        json={"dest_counts": {}, "dest_checksums": {}},
    ).status_code == 404
    assert client.post(
        f"/api/v1/storage/move/{move_id_a}/complete-purge",
        headers=headers_b,
    ).status_code == 404

    # Abort Account A's move cleanly, switch to device mode, verify FR-ACC-12 & FR-ACC-11
    assert client.post(
        f"/api/v1/storage/move/{move_id_a}/abort",
        headers=headers_a,
        json={"reason": "test cleanup"},
    ).status_code == 200
    assert client.post(
        "/api/v1/storage/choice",
        headers=headers_a,
        json={"storage_mode": "device", "acknowledged_consequences": True},
    ).status_code == 200

    # FR-ACC-12: signing in to a local-mode account explicitly returns the second-device notice
    me = client.get("/api/v1/auth/me", headers=headers_a)
    assert me.status_code == 200
    me_acc = me.json()["account"]
    assert me_acc["storage_mode"] == "device"
    assert me_acc["second_device_local_notice"] is not None
    assert "device" in me_acc["second_device_local_notice"].lower()

    # FR-ACC-11: account deletion preview offers local device-copy deletion as an explicit separate step
    del_preview = client.get("/api/v1/settings/deletion-preview", headers=headers_a)
    assert del_preview.status_code == 200
    assert del_preview.json()["device_copy_separate_step"]["required_if_local_copy_exists"] is True
