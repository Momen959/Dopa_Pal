"""Shared real-session authentication helpers for pytest (Flow 7a — FR-ACC-01, 02, 04).

Never bypasses `get_current_user` or `auth_service.resolve_session_user`: every test client
authenticates with a real `AccountSession` SHA-256-hashed bearer token in the isolated DB.
"""

from __future__ import annotations

import datetime
from typing import Optional

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.models.auth import AccountCredential
from app.models.user import User
from app.services import auth_service


def issue_test_session(
    SessionLocal,
    *,
    user_id: Optional[int] = None,
    email: str = "tester@dopapal.app",
    name: str = "Test User",
    password: str = "TestPassword123!",
    language: str = "en",
) -> tuple[int, str]:
    """Ensure a real account exists in `SessionLocal` and return `(account_id, raw_bearer_token)`."""
    db = SessionLocal()
    try:
        user: Optional[User] = None
        if user_id is not None:
            user = db.query(User).filter(User.id == user_id).first()
        else:
            user = db.query(User).order_by(User.id.asc()).first()

        if user is None:
            user, _sess, raw_token = auth_service.register_account(
                db,
                email=email,
                password=password,
                name=name,
                language=language,
                wake_time_pref=datetime.time(7, 30),
                session_label="pytest",
            )
            return user.id, raw_token

        cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
        if cred is None:
            db.add(
                AccountCredential(
                    account_id=user.id,
                    kind="password",
                    hash=auth_service.hash_password(password),
                    requires_password_setup=False,
                    updated_at=auth_service.utcnow_naive(),
                )
            )
            db.commit()

        _sess, raw_token = auth_service.create_session(db, user.id, label="pytest")
        return user.id, raw_token
    finally:
        db.close()


def make_authenticated_client(
    app: FastAPI,
    SessionLocal,
    *,
    user_id: Optional[int] = None,
    email: str = "tester@dopapal.app",
    name: str = "Test User",
    password: str = "TestPassword123!",
    language: str = "en",
) -> TestClient:
    """Create a `TestClient` authenticated with a real expiring Bearer session token."""
    account_id, raw_token = issue_test_session(
        SessionLocal,
        user_id=user_id,
        email=email,
        name=name,
        password=password,
        language=language,
    )
    client = TestClient(app, headers={"Authorization": f"Bearer {raw_token}"})
    client.auth_token = raw_token  # type: ignore[attr-defined]
    client.account_id = account_id  # type: ignore[attr-defined]
    return client
