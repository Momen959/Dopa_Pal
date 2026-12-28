"""Tests for SRS v1.4 Flow 7a (Accounts, Sessions & Scoping: FR-ACC-01, 02, 04, 10, 14; AC-ACC-01, 02; locked TBD-07)."""

from __future__ import annotations

import datetime
import hashlib
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

from app.core.database import Base, get_db
from app.main import app
from app.models.auth import AccountCredential, AccountSession
from app.models.day import DayResizeProposal
from app.models.interrupt import BubbleQueueItem, InterruptEvent
from app.models.memory import TaskDraft
from app.models.sync import SyncQueueItem
from app.models.task import SubBlock, Task
from app.models.user import User
from app.services import auth_service


def _isolated_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return SessionLocal, engine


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


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_argon2id_hashing_parameters_and_no_plaintext_storage():
    """FR-ACC-14 / locked TBD-07: email+password base account uses Argon2id (m=65536,t=3,p=4) with random salt
    and stores zero plaintext passwords or raw session tokens."""
    SessionLocal, _ = _isolated_db()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, TestClient(app) as client:
            pw = "CorrectHorseBattery99!"
            r1 = client.post("/api/v1/auth/register", json={
                "email": "alice@dopapal.app",
                "password": pw,
                "name": "Alice",
            })
            assert r1.status_code == 201, r1.text
            b1 = r1.json()
            tok1 = b1["access_token"]
            acc1_id = b1["account"]["account_id"]

            # Second account with identical password must get a distinct salt/hash
            r2 = client.post("/api/v1/auth/register", json={
                "email": "bob@dopapal.app",
                "password": pw,
                "name": "Bob",
            })
            assert r2.status_code == 201, r2.text
            acc2_id = r2.json()["account"]["account_id"]

            # Duplicate email rejected with 409
            r_dup = client.post("/api/v1/auth/register", json={
                "email": "ALICE@dopapal.app",
                "password": pw,
                "name": "Alice Dup",
            })
            assert r_dup.status_code == 409

            db = SessionLocal()
            try:
                c1 = db.query(AccountCredential).filter(AccountCredential.account_id == acc1_id).one()
                c2 = db.query(AccountCredential).filter(AccountCredential.account_id == acc2_id).one()

                # Explicit Argon2id PHC prefix & parameters
                assert c1.kind == "password"
                assert c1.hash is not None
                assert c1.hash.startswith("$argon2id$v=19$m=65536,t=3,p=4$"), c1.hash
                assert c2.hash.startswith("$argon2id$v=19$m=65536,t=3,p=4$"), c2.hash
                assert c1.hash != c2.hash  # distinct random 16-byte salts
                assert pw not in c1.hash

                # Session stored ONLY as SHA-256 hex digest, never raw token
                expected_hash = hashlib.sha256(tok1.encode("utf-8")).hexdigest()
                sess = db.query(AccountSession).filter(AccountSession.account_id == acc1_id).one()
                assert sess.token_hash == expected_hash
                assert tok1 != sess.token_hash
                assert sess.expires_at > sess.issued_at
                assert sess.revoked_at is None
            finally:
                db.close()

            # Password login verifies Argon2id cleanly & rejects wrong password
            ok_login = client.post("/api/v1/auth/login", json={"email": "alice@dopapal.app", "password": pw})
            assert ok_login.status_code == 200
            assert ok_login.json()["access_token"].startswith("dp_")

            bad_login = client.post("/api/v1/auth/login", json={"email": "alice@dopapal.app", "password": "WrongPassword123!"})
            assert bad_login.status_code == 401

            # Plaintext password never appears in /auth/me or /settings/export
            me = client.get("/api/v1/auth/me", headers=_auth_header(tok1))
            assert me.status_code == 200
            assert pw not in me.text
            assert "$argon2id$" not in me.text

            exp = client.get("/api/v1/settings/export", headers=_auth_header(tok1))
            assert exp.status_code == 200
            assert pw not in exp.text
            assert "$argon2id$" not in exp.text
    finally:
        app.dependency_overrides.clear()


def test_unauthenticated_requests_rejected_401_and_zero_default_user_fallback():
    """FR-ACC-01, FR-ACC-02: with zero credentials, every protected route returns 401 and creates 0 users."""
    SessionLocal, _ = _isolated_db()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, TestClient(app) as client:
            protected_checks = [
                ("GET", "/api/v1/auth/me"),
                ("GET", "/api/v1/tasks"),
                ("GET", "/api/v1/tasks/paged"),
                ("GET", "/api/v1/drafts"),
                ("GET", "/api/v1/day/today"),
                ("GET", "/api/v1/interrupts/state"),
                ("GET", "/api/v1/sync/queue"),
                ("GET", "/api/v1/assistant/proposals"),
                ("GET", "/api/v1/settings"),
                ("GET", "/api/v1/orb/state"),
                ("GET", "/api/v1/orb/devices"),
                ("GET", "/api/v1/rewards/unlocked"),
                ("GET", "/api/v1/integrations/status"),
                ("GET", "/api/v1/chat/history"),
            ]
            for method, path in protected_checks:
                res = client.request(method, path)
                assert res.status_code == 401, f"{method} {path} returned {res.status_code}, expected 401"

            # Unauthenticated WebSockets must also be rejected with close code 4001
            with pytest.raises(WebSocketDisconnect) as exc_ws1:
                with client.websocket_connect("/api/v1/ws/1"):
                    pass
            assert exc_ws1.value.code == 4001

            with pytest.raises(WebSocketDisconnect) as exc_ws2:
                with client.websocket_connect("/api/v1/ws/orb"):
                    pass
            assert exc_ws2.value.code == 4001

            # Zero default user rows were created
            db = SessionLocal()
            try:
                assert db.query(User).count() == 0
            finally:
                db.close()
    finally:
        app.dependency_overrides.clear()


def test_session_revocation_and_expiry_actually_reject_token():
    """FR-ACC-04, FR-ACC-10, AC-ACC-02: issue token -> use (200) -> revoke -> reuse exact token (401);
    expired tokens also rejected (401)."""
    SessionLocal, _ = _isolated_db()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, TestClient(app) as client:
            reg = client.post("/api/v1/auth/register", json={
                "email": "revoke@dopapal.app",
                "password": "StrongPassword123!",
                "name": "Revoke Test",
            })
            assert reg.status_code == 201
            tok1 = reg.json()["access_token"]

            # 1. Token works before revocation
            assert client.get("/api/v1/auth/me", headers=_auth_header(tok1)).status_code == 200
            assert client.get("/api/v1/tasks", headers=_auth_header(tok1)).status_code == 200

            # 2. Revoke via /auth/logout -> exact same token MUST be rejected immediately
            out = client.post("/api/v1/auth/logout", headers=_auth_header(tok1))
            assert out.status_code == 200
            assert out.json()["logged_out"] is True

            assert client.get("/api/v1/auth/me", headers=_auth_header(tok1)).status_code == 401
            assert client.get("/api/v1/tasks", headers=_auth_header(tok1)).status_code == 401

            # 3. Issue two more sessions: revoke session 2 by ID from session 3
            l2 = client.post("/api/v1/auth/login", json={"email": "revoke@dopapal.app", "password": "StrongPassword123!", "session_label": "laptop"}).json()
            l3 = client.post("/api/v1/auth/login", json={"email": "revoke@dopapal.app", "password": "StrongPassword123!", "session_label": "desktop"}).json()
            tok2, sid2 = l2["access_token"], l2["session_id"]
            tok3, sid3 = l3["access_token"], l3["session_id"]

            assert client.get("/api/v1/auth/me", headers=_auth_header(tok2)).status_code == 200
            rev = client.post(f"/api/v1/auth/sessions/{sid2}/revoke", headers=_auth_header(tok3))
            assert rev.status_code == 200
            assert client.get("/api/v1/auth/me", headers=_auth_header(tok2)).status_code == 401
            assert client.get("/api/v1/auth/me", headers=_auth_header(tok3)).status_code == 200

            # 4. Expiry enforcement: backdate session 3's expires_at -> immediate 401
            db = SessionLocal()
            try:
                s3 = db.query(AccountSession).filter(AccountSession.session_id == sid3).one()
                s3.expires_at = auth_service.utcnow_naive() - datetime.timedelta(minutes=2)
                db.commit()
            finally:
                db.close()

            assert client.get("/api/v1/auth/me", headers=_auth_header(tok3)).status_code == 401

            # 5. Logout-all revokes all active sessions at once
            l4 = client.post("/api/v1/auth/login", json={"email": "revoke@dopapal.app", "password": "StrongPassword123!"}).json()
            l5 = client.post("/api/v1/auth/login", json={"email": "revoke@dopapal.app", "password": "StrongPassword123!"}).json()
            res_all = client.post("/api/v1/auth/logout-all", headers=_auth_header(l4["access_token"]))
            assert res_all.status_code == 200
            assert res_all.json()["revoked_count"] >= 2
            assert client.get("/api/v1/auth/me", headers=_auth_header(l4["access_token"])).status_code == 401
            assert client.get("/api/v1/auth/me", headers=_auth_header(l5["access_token"])).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_migrated_default_user_claim_preserves_rows_and_locks_after_claim():
    """Additive migration path: existing default user owns pre-existing tasks/blocks/drafts, claims password once,
    retains identical row counts, and rejects a second claim attempt (409)."""
    SessionLocal, _ = _isolated_db()
    db = SessionLocal()
    try:
        # Simulate post-migration-0009 state of an existing pre-Flow-7 DB
        user = User(
            email="default_user@dopapal.app",
            name="Default User",
            language="en",
            wake_time_pref=datetime.time(7, 30),
            state="active",
            storage_mode="server",
        )
        db.add(user)
        db.flush()
        db.add(AccountCredential(
            account_id=user.id,
            kind="password",
            hash=None,
            requires_password_setup=True,
        ))
        task = Task(
            user_id=user.id,
            title="Existing Thesis Draft",
            raw_source_text="Existing Thesis Draft",
            source_type="manual",
            deadline=datetime.datetime.now() + datetime.timedelta(days=3),
            estimated_hours=2.0,
            status="pending",
            pinch_score=70.0,
        )
        db.add(task)
        db.flush()
        db.add(SubBlock(
            task_id=task.id,
            sequence=1,
            title="Outline chapter 1",
            duration_minutes=60,
            scheduled_date=datetime.date.today(),
            status="pending",
        ))
        db.add(TaskDraft(
            id=str(uuid.uuid4()),
            user_id=user.id,
            title="Buy lab notebook",
            source_type="manual",
            status="draft",
            blocks_json=[],
        ))
        db.commit()
        user_id = user.id
    finally:
        db.close()

    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, TestClient(app) as client:
            ms = client.get("/api/v1/auth/migration-status")
            assert ms.status_code == 200
            assert ms.json()["has_unclaimed_migrated_account"] is True
            assert ms.json()["email"] == "default_user@dopapal.app"

            # Password login before claiming refuses with 409
            pre = client.post("/api/v1/auth/login", json={
                "email": "default_user@dopapal.app",
                "password": "MyNewPassword123!",
            })
            assert pre.status_code == 409

            # One-time claim sets Argon2id hash & returns active session owning all preserved rows
            claimed = client.post("/api/v1/auth/claim-migrated", json={
                "email": "default_user@dopapal.app",
                "password": "MyNewPassword123!",
                "name": "Momen",
            })
            assert claimed.status_code == 200, claimed.text
            tok = claimed.json()["access_token"]
            assert claimed.json()["account"]["account_id"] == user_id

            # Existing rows still owned by this exact account
            tasks = client.get("/api/v1/tasks", headers=_auth_header(tok)).json()
            assert len(tasks) == 1
            assert tasks[0]["title"] == "Existing Thesis Draft"
            assert len(tasks[0]["sub_blocks"]) == 1
            drafts = client.get("/api/v1/drafts", headers=_auth_header(tok)).json()["drafts"]
            assert len(drafts) == 1

            # Second claim attempt is permanently locked out (409)
            second = client.post("/api/v1/auth/claim-migrated", json={
                "email": "default_user@dopapal.app",
                "password": "AnotherPassword456!",
            })
            assert second.status_code == 409

            # Standard login now works cleanly
            login_ok = client.post("/api/v1/auth/login", json={
                "email": "default_user@dopapal.app",
                "password": "MyNewPassword123!",
            })
            assert login_ok.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_cross_account_isolation_returns_404_never_200_or_403():
    """AC-ACC-01 / FR-ACC-01 / FR-ACC-02:
    Account A requests EVERY ID-addressed resource owned by Account B (task, sub-block, draft,
    assistant proposal, spread proposal, day resize proposal, sync queue item, bubble queue item,
    interrupt event, orb device, checklist item, session) and receives HTTP 404 — NEVER 200 and NEVER 403.
    Account B's data remains completely untouched, and Account A's list endpoints show zero of Account B's rows."""
    SessionLocal, _ = _isolated_db()
    p1, p2, p3, p4, p5, p6, p7 = _patch_lifespan()
    try:
        with p1, p2, p3, p4, p5, p6, p7, TestClient(app) as client:
            # Register Account A & Account B
            ra = client.post("/api/v1/auth/register", json={
                "email": "account_a@dopapal.app",
                "password": "AccountAPassword1!",
                "name": "Account A",
            })
            rb = client.post("/api/v1/auth/register", json={
                "email": "account_b@dopapal.app",
                "password": "AccountBPassword2!",
                "name": "Account B",
            })
            assert ra.status_code == 201 and rb.status_code == 201
            tok_a = ra.json()["access_token"]
            tok_b = rb.json()["access_token"]
            acc_b_id = rb.json()["account"]["account_id"]
            sess_b_id = rb.json()["session_id"]
            ha = _auth_header(tok_a)
            hb = _auth_header(tok_b)

            # Seed Account B's resources via real API endpoints & DB where needed
            deadline_iso = (datetime.datetime.now() + datetime.timedelta(days=5)).replace(microsecond=0).isoformat()
            new_dl_iso = (datetime.datetime.now() + datetime.timedelta(days=7)).replace(microsecond=0).isoformat()

            # 1. Task + Sub-block owned by Account B
            t_res = client.post("/api/v1/tasks/create", headers=hb, json={
                "title": "Account B Secret Project",
                "deadline": deadline_iso,
                "estimated_hours": 2.0,
                "source_type": "manual",
            })
            assert t_res.status_code == 201, t_res.text
            task_b_id = t_res.json()["id"]
            block_b_id = t_res.json()["sub_blocks"][0]["id"]

            # 2. Capture Draft owned by Account B
            d_res = client.post("/api/v1/drafts", headers=hb, json={
                "raw_text": "Account B private draft tomorrow takes 1 hour",
                "source_type": "manual",
            })
            assert d_res.status_code == 200, d_res.text
            draft_b_id = d_res.json()["draft"]["id"]

            # 3. Assistant Proposal owned by Account B
            ap_res = client.post("/api/v1/assistant/proposals", headers=hb, json={
                "items": [{"kind": "edit_task", "arguments": {"task_id": task_b_id, "title": "Renamed B"}}],
                "summary": "Rename B task",
            })
            assert ap_res.status_code == 200, ap_res.text
            ast_prop_b_id = ap_res.json()["proposal"]["proposal_id"]

            # 4. Spread Proposal owned by Account B
            sp_res = client.post(
                f"/api/v1/tasks/{task_b_id}/deadline-proposal",
                headers=hb,
                json={"deadline": new_dl_iso},
            )
            assert sp_res.status_code == 200, sp_res.text
            spread_prop_b_id = sp_res.json()["proposal_id"]

            # 5. Focus Orb Device & Checklist Item owned by Account B
            orb_pair = client.post("/api/v1/orb/devices/pair", headers=hb, json={"name": "B Desk Orb"})
            assert orb_pair.status_code == 200
            orb_dev_b_id = orb_pair.json()["device"]["id"]

            chk_res = client.post("/api/v1/orb/checklist", headers=hb, json={"name": "B Keys", "rfid_uid": "AA:BB:CC:01"})
            assert chk_res.status_code == 200
            checklist_b_id = chk_res.json()["item"]["id"]

            # 6. Day Resize Proposal, Sync Queue Item, Bubble Queue Item & Interrupt Event owned by Account B
            day_prop_b_id = str(uuid.uuid4())
            sync_item_b_id = str(uuid.uuid4())
            bubble_item_b_id = str(uuid.uuid4())
            interrupt_ev_b_id = str(uuid.uuid4())
            now_naive = auth_service.utcnow_naive()

            db = SessionLocal()
            try:
                db.add(DayResizeProposal(
                    id=day_prop_b_id,
                    account_id=acc_b_id,
                    day=datetime.date.today(),
                    reason="B resize proposal",
                    proposed_balance=40,
                    proposed_moves=[],
                    status="pending",
                ))
                db.add(SyncQueueItem(
                    item_id=sync_item_b_id,
                    account_id=acc_b_id,
                    provider="notion",
                    external_id="notion-secret-b-1",
                    title="Account B Notion Issue",
                    confidence=0.92,
                    state="queued",
                    found_at=now_naive,
                ))
                db.add(BubbleQueueItem(
                    item_id=bubble_item_b_id,
                    account_id=acc_b_id,
                    kind="pp_earned",
                    title="Account B quiet note",
                    body="Secret note",
                    status="waiting",
                    created_at=now_naive,
                ))
                db.add(InterruptEvent(
                    event_id=interrupt_ev_b_id,
                    account_id=acc_b_id,
                    cls="hard_deadline",
                    subject_id=task_b_id,
                    dedup_key=f"hard_deadline:{task_b_id}",
                    title="Account B deadline alert",
                    message="Due soon",
                    status="delivered",
                    raised_at=now_naive,
                ))
                db.commit()
            finally:
                db.close()

            # Exhaustive cross-account requests by Account A targeting Account B's IDs
            cross_account_matrix: list[tuple[str, str, str, dict | None]] = [
                ("Task GET", "GET", f"/api/v1/tasks/{task_b_id}", None),
                ("Task detail GET", "GET", f"/api/v1/tasks/{task_b_id}/detail", None),
                ("Task PATCH", "PATCH", f"/api/v1/tasks/{task_b_id}", {"title": "Hijacked"}),
                ("Task DELETE", "DELETE", f"/api/v1/tasks/{task_b_id}", None),
                ("Task complete POST", "POST", f"/api/v1/tasks/{task_b_id}/complete", {"mark_remaining_blocks": True}),
                ("Task move-tomorrow POST", "POST", f"/api/v1/tasks/{task_b_id}/move-tomorrow", {}),
                ("Task deadline-proposal POST", "POST", f"/api/v1/tasks/{task_b_id}/deadline-proposal", {"deadline": new_dl_iso}),
                ("Task retry-propagation POST", "POST", f"/api/v1/tasks/{task_b_id}/retry-propagation", None),
                ("Day complete-task POST", "POST", f"/api/v1/day/complete-task/{task_b_id}", {}),
                ("Block GET", "GET", f"/api/v1/sub-blocks/{block_b_id}", None),
                ("Block PATCH", "PATCH", f"/api/v1/sub-blocks/{block_b_id}", {"title": "Hijacked block"}),
                ("Block complete POST", "POST", f"/api/v1/sub-blocks/{block_b_id}/complete", {}),
                ("Day complete-block POST", "POST", f"/api/v1/day/complete-block/{block_b_id}", {}),
                ("Block proposal POST", "POST", f"/api/v1/tasks/{task_b_id}/blocks/{block_b_id}/proposal", {"duration_minutes": 30}),
                ("Orb session start w/ B block POST", "POST", "/api/v1/orb/session/start", {"sub_block_id": block_b_id}),
                ("Draft GET", "GET", f"/api/v1/drafts/{draft_b_id}", None),
                ("Draft PATCH", "PATCH", f"/api/v1/drafts/{draft_b_id}", {"title": "Hijacked draft"}),
                ("Draft confirm POST", "POST", f"/api/v1/drafts/{draft_b_id}/confirm", {"allow_no_deadline": True}),
                ("Draft discard POST", "POST", f"/api/v1/drafts/{draft_b_id}/discard", None),
                ("Assistant proposal GET", "GET", f"/api/v1/assistant/proposals/{ast_prop_b_id}", None),
                ("Assistant proposal accept POST", "POST", f"/api/v1/assistant/proposals/{ast_prop_b_id}/accept", None),
                ("Assistant proposal edit POST", "POST", f"/api/v1/assistant/proposals/{ast_prop_b_id}/edit", {"summary": "Hijack"}),
                ("Assistant proposal cancel POST", "POST", f"/api/v1/assistant/proposals/{ast_prop_b_id}/cancel", None),
                ("Legacy action confirm POST", "POST", f"/api/v1/chat/actions/{ast_prop_b_id}/confirm", None),
                ("Legacy action cancel POST", "POST", f"/api/v1/chat/actions/{ast_prop_b_id}/cancel", None),
                ("Spread proposal confirm POST", "POST", f"/api/v1/spread-proposals/{spread_prop_b_id}/confirm", None),
                ("Spread proposal cancel POST", "POST", f"/api/v1/spread-proposals/{spread_prop_b_id}/cancel", None),
                ("Day resize proposal confirm POST", "POST", f"/api/v1/day/checkup/proposals/{day_prop_b_id}/confirm", None),
                ("Day resize proposal cancel POST", "POST", f"/api/v1/day/checkup/proposals/{day_prop_b_id}/cancel", None),
                ("Sync queue item GET", "GET", f"/api/v1/sync/queue/{sync_item_b_id}", None),
                ("Sync queue item keep POST", "POST", f"/api/v1/sync/queue/{sync_item_b_id}/keep", None),
                ("Sync queue item dismiss POST", "POST", f"/api/v1/sync/queue/{sync_item_b_id}/dismiss", {"reason": "not_mine"}),
                ("Bubble queue item dismiss POST", "POST", f"/api/v1/interrupts/queue/{bubble_item_b_id}/dismiss", None),
                ("Interrupt event act POST", "POST", f"/api/v1/interrupts/events/{interrupt_ev_b_id}/act", {"action": "dismiss"}),
                ("Orb state w/ B device_id GET", "GET", f"/api/v1/orb/state?device_id={orb_dev_b_id}", None),
                ("Orb device PATCH", "PATCH", f"/api/v1/orb/devices/{orb_dev_b_id}", {"name": "Hijacked Orb"}),
                ("Orb device DELETE", "DELETE", f"/api/v1/orb/devices/{orb_dev_b_id}", None),
                ("Orb checklist PATCH", "PATCH", f"/api/v1/orb/checklist/{checklist_b_id}", {"name": "Hijacked Keys"}),
                ("Orb checklist DELETE", "DELETE", f"/api/v1/orb/checklist/{checklist_b_id}", None),
                ("Session revoke POST", "POST", f"/api/v1/auth/sessions/{sess_b_id}/revoke", None),
            ]

            for label, method, path, body in cross_account_matrix:
                resp = client.request(method, path, headers=ha, json=body) if body is not None else client.request(method, path, headers=ha)
                assert resp.status_code != 200, f"LEAK (200) on {label} ({method} {path})"
                assert resp.status_code != 403, f"EXISTENCE LEAK (403) on {label} ({method} {path})"
                assert resp.status_code == 404, f"Expected 404 on {label} ({method} {path}), got {resp.status_code}: {resp.text}"

            # Cross-account WebSocket attempt: Account A token targeting Account B user_id must close 4001
            with pytest.raises(WebSocketDisconnect) as ws_err:
                with client.websocket_connect(f"/api/v1/ws/{acc_b_id}?token={tok_a}"):
                    pass
            assert ws_err.value.code == 4001

            # Account A's list endpoints contain ZERO of Account B's records
            assert client.get("/api/v1/tasks", headers=ha).json() == []
            assert client.get("/api/v1/tasks/paged", headers=ha).json()["total"] == 0
            assert client.get("/api/v1/drafts", headers=ha).json()["drafts"] == []
            assert client.get("/api/v1/assistant/proposals", headers=ha).json()["proposals"] == []
            assert client.get("/api/v1/sync/queue", headers=ha).json()["total_count"] == 0
            assert client.get("/api/v1/interrupts/queue", headers=ha).json()["count"] == 0
            assert all(d["id"] != orb_dev_b_id for d in client.get("/api/v1/orb/devices", headers=ha).json()["devices"])
            assert all(s["session_id"] != sess_b_id for s in client.get("/api/v1/auth/sessions", headers=ha).json()["sessions"])

            # Account B's resources remain intact and accessible by Account B
            assert client.get(f"/api/v1/tasks/{task_b_id}", headers=hb).json()["title"] == "Account B Secret Project"
            assert client.get(f"/api/v1/drafts/{draft_b_id}", headers=hb).status_code == 200
            assert client.get(f"/api/v1/assistant/proposals/{ast_prop_b_id}", headers=hb).json()["proposal"]["state"] == "pending"
            assert client.get(f"/api/v1/sync/queue/{sync_item_b_id}", headers=hb).json()["item"]["state"] == "queued"
            assert client.get("/api/v1/auth/me", headers=hb).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_schema_constraints_non_null_account_id_and_check_constraints():
    """ERD v1.4 §17.1 Tables 7-9: non-null account_id and CHECK constraints enforced at DB level."""
    SessionLocal, _ = _isolated_db()
    db = SessionLocal()
    try:
        # NULL account_id on account_sessions rejected
        db.add(AccountSession(
            token_hash="a" * 64,
            account_id=None,  # type: ignore[arg-type]
            session_id=str(uuid.uuid4()),
            expires_at=auth_service.utcnow_naive() + datetime.timedelta(days=1),
        ))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Invalid user state rejected by CHECK
        db.add(User(email="badstate@d.app", name="Bad", wake_time_pref=datetime.time(7, 30), state="suspended"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Invalid storage_mode rejected by CHECK
        db.add(User(email="badstore@d.app", name="Bad2", wake_time_pref=datetime.time(7, 30), storage_mode="cloud_sync"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Valid user + invalid credential kind rejected by CHECK
        u = User(email="valid@d.app", name="Valid", wake_time_pref=datetime.time(7, 30), state="active", storage_mode="server")
        db.add(u)
        db.commit()
        db.refresh(u)

        db.add(AccountCredential(account_id=u.id, kind="magic_link", hash="x"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()
        app.dependency_overrides.clear()
