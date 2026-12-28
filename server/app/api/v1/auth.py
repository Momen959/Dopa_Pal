"""Flow 7a — Account & Session Authentication Router (SRS v1.4 FR-ACC-01, 02, 04, 10, 14; locked TBD-07).

Email + Argon2id password is the base account credential; Google OAuth attaches later as an
optional linked provider and is never the only way in.
"""

from __future__ import annotations

import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_session, get_current_user
from app.core.database import get_db
from app.models.auth import AccountCredential, AccountSession
from app.models.user import User
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["Accounts & Sessions"])


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=256)
    name: str = Field(..., min_length=1, max_length=255)
    language: str = Field(default="en", max_length=10)
    wake_time_pref: Optional[str] = None
    session_label: Optional[str] = Field(default="desktop", max_length=120)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=256)
    session_label: Optional[str] = Field(default="desktop", max_length=120)


class ClaimMigratedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=256)
    new_email: Optional[str] = Field(default=None, max_length=255)
    name: Optional[str] = Field(default=None, max_length=255)
    session_label: Optional[str] = Field(default="desktop", max_length=120)


def _parse_wake_time(raw: Optional[str]) -> datetime.time:
    if not raw:
        return datetime.time(7, 30)
    parts = raw.strip().split(":")
    if len(parts) not in (2, 3):
        raise HTTPException(status_code=422, detail="wake_time_pref must be HH:MM or HH:MM:SS")
    try:
        return datetime.time(int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) == 3 else 0)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid wake_time_pref time values") from exc


@router.get("/migration-status")
def api_migration_status(db: Session = Depends(get_db)):
    """Report whether a pre-Flow-7 migrated default account is waiting for one-time password setup."""
    unclaimed = auth_service.get_unclaimed_migrated_account(db)
    return {
        "has_unclaimed_migrated_account": unclaimed is not None,
        "email": unclaimed.email if unclaimed else None,
        "name": unclaimed.name if unclaimed else None,
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def api_register(payload: RegisterRequest, db: Session = Depends(get_db)):
    """Create a real email+password account (Argon2id) and issue an expiring session token."""
    wake = _parse_wake_time(payload.wake_time_pref)
    try:
        user, sess, raw_token = auth_service.register_account(
            db,
            email=payload.email,
            password=payload.password,
            name=payload.name,
            language=payload.language,
            wake_time_pref=wake,
            session_label=payload.session_label,
        )
    except auth_service.AuthConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except auth_service.AuthValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))

    cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "session_id": sess.session_id,
        "expires_at": sess.expires_at.isoformat(),
        "account": auth_service.serialize_account(user, cred),
    }


@router.post("/login")
def api_login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate an email+password account via Argon2id and issue an expiring session token."""
    try:
        user, sess, raw_token = auth_service.authenticate_password(
            db,
            email=payload.email,
            password=payload.password,
            session_label=payload.session_label,
        )
    except auth_service.AuthPasswordSetupRequiredError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except (auth_service.AuthInvalidCredentialsError, auth_service.AuthValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "session_id": sess.session_id,
        "expires_at": sess.expires_at.isoformat(),
        "account": auth_service.serialize_account(user, cred),
    }


@router.post("/claim-migrated")
def api_claim_migrated_account(payload: ClaimMigratedRequest, db: Session = Depends(get_db)):
    """One-time password setup for a pre-Flow-7 migrated account owning pre-existing rows."""
    try:
        user, sess, raw_token = auth_service.claim_migrated_account(
            db,
            email=payload.email,
            new_password=payload.password,
            new_email=payload.new_email,
            name=payload.name,
            session_label=payload.session_label,
        )
    except auth_service.AuthConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except auth_service.AuthValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except auth_service.AuthInvalidCredentialsError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "session_id": sess.session_id,
        "expires_at": sess.expires_at.isoformat(),
        "account": auth_service.serialize_account(user, cred),
    }


@router.get("/me")
def api_auth_me(
    ctx: tuple[User, AccountSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
):
    """Return the signed-in account and active session metadata (requires valid Bearer token)."""
    user, sess = ctx
    cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
    return {
        "account": auth_service.serialize_account(user, cred),
        "session": {
            "session_id": sess.session_id,
            "label": sess.label,
            "issued_at": sess.issued_at.isoformat() if sess.issued_at else None,
            "expires_at": sess.expires_at.isoformat() if sess.expires_at else None,
        },
    }


@router.post("/logout")
def api_logout(
    ctx: tuple[User, AccountSession] = Depends(get_current_session),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """FR-ACC-10: revoke the current bearer token immediately; reusing it afterwards returns 401."""
    user, sess = ctx
    auth_service.revoke_session_by_token(db, authorization)
    return {
        "logged_out": True,
        "account_id": user.id,
        "revoked_session_id": sess.session_id,
    }


@router.post("/logout-all")
def api_logout_all(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke every active session belonging to the signed-in account."""
    revoked_count = auth_service.revoke_all_sessions(db, user.id)
    return {"logged_out_all": True, "revoked_count": revoked_count}


@router.get("/sessions")
def api_list_sessions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List sessions owned by the signed-in account (never returns token hashes)."""
    return {"sessions": auth_service.list_account_sessions(db, user.id)}


@router.post("/sessions/{session_id}/revoke")
def api_revoke_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke one session belonging to the signed-in account (returns 404 for another account's session)."""
    ok = auth_service.revoke_session_by_id(db, user.id, session_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    return {"revoked": True, "session_id": session_id}
