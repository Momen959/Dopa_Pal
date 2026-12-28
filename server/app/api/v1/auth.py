"""Flow 7a — Account & Session Authentication Router (SRS v1.4 FR-ACC-01, 02, 04, 10, 14; locked TBD-07).

Email + Argon2id password is the base account credential; Google OAuth attaches later as an
optional linked provider and is never the only way in.
"""

from __future__ import annotations

import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_session, get_current_user
from app.core.database import get_db
from app.models.auth import AccountCredential, AccountSession
from app.models.user import User
from app.services import auth_service, locale_service

router = APIRouter(prefix="/auth", tags=["Accounts & Sessions"])


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=auth_service.MIN_PASSWORD_LENGTH, max_length=auth_service.MAX_PASSWORD_LENGTH)
    name: str = Field(..., min_length=1, max_length=255)
    language: Optional[str] = Field(default=None, max_length=16)
    detected_locale: Optional[str] = Field(default=None, max_length=32)
    wake_time_pref: Optional[str] = None
    session_label: Optional[str] = Field(default="desktop", max_length=120)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=auth_service.MAX_PASSWORD_LENGTH)
    session_label: Optional[str] = Field(default="desktop", max_length=120)


class ClaimMigratedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=auth_service.MIN_PASSWORD_LENGTH, max_length=auth_service.MAX_PASSWORD_LENGTH)
    new_email: Optional[str] = Field(default=None, max_length=255)
    name: Optional[str] = Field(default=None, max_length=255)
    claim_token: Optional[str] = Field(default=None, max_length=256)
    session_label: Optional[str] = Field(default="desktop", max_length=120)


def _request_client_host(request: Request) -> str:
    return (request.client.host if request.client else None) or "unknown"


def _has_forwarded_headers(request: Request) -> bool:
    return bool(
        request.headers.get("x-forwarded-for")
        or request.headers.get("forwarded")
        or request.headers.get("x-real-ip")
    )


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
    """Report ONLY the boolean whether an unclaimed migrated account exists (zero PII or topology)."""
    unclaimed = auth_service.get_unclaimed_migrated_account(db)
    return {
        "has_unclaimed_migrated_account": unclaimed is not None,
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def api_register(
    payload: RegisterRequest,
    accept_language: Optional[str] = Header(default=None, alias="Accept-Language"),
    db: Session = Depends(get_db),
):
    """Create a real email+password account (Argon2id) and agree on system locale before onboarding (FR-LOC-10)."""
    wake = _parse_wake_time(payload.wake_time_pref)
    agreed_detected = locale_service.detect_locale_from_accept_language(
        accept_language, explicit_locale=payload.detected_locale or payload.language
    )
    try:
        user, sess, raw_token = auth_service.register_account(
            db,
            email=payload.email,
            password=payload.password,
            name=payload.name,
            language=payload.language or agreed_detected,
            detected_locale=agreed_detected,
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
def api_login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    """Authenticate an email+password account via Argon2id with per-account & per-IP throttling."""
    client_ip = _request_client_host(request)
    norm_key = (payload.email or "").strip().lower()
    try:
        auth_service.login_throttle.check(client_ip, norm_key)
    except auth_service.AuthRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )

    try:
        user, sess, raw_token = auth_service.authenticate_password(
            db,
            email=payload.email,
            password=payload.password,
            session_label=payload.session_label,
        )
    except auth_service.AuthPasswordSetupRequiredError as exc:
        auth_service.login_throttle.record_failure(client_ip, norm_key)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except (auth_service.AuthInvalidCredentialsError, auth_service.AuthValidationError) as exc:
        auth_service.login_throttle.record_failure(client_ip, norm_key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    auth_service.login_throttle.record_success(client_ip, norm_key)
    cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "session_id": sess.session_id,
        "expires_at": sess.expires_at.isoformat(),
        "account": auth_service.serialize_account(user, cred),
    }


@router.post("/claim-migrated")
def api_claim_migrated_account(
    payload: ClaimMigratedRequest,
    request: Request,
    x_migration_claim_token: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """One-time password setup for a pre-Flow-7 migrated account owning pre-existing rows.

    Gated strictly to:
      1. Unclaimed-only (`requires_password_setup=True, hash IS NULL`), AND
      2. Direct non-proxied localhost OR valid one-time startup claim token (`claim_token` / `X-Migration-Claim-Token`).
    """
    client_ip = _request_client_host(request)
    norm_key = (payload.email or "").strip().lower()
    try:
        auth_service.login_throttle.check(client_ip, f"claim:{norm_key}")
    except auth_service.AuthRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        )

    provided_token = payload.claim_token or x_migration_claim_token
    try:
        auth_service.verify_migration_claim_gate(
            client_host=client_ip,
            forwarded_headers_present=_has_forwarded_headers(request),
            provided_claim_token=provided_token,
        )
    except auth_service.AuthClaimGateError as exc:
        auth_service.login_throttle.record_failure(client_ip, f"claim:{norm_key}")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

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
        auth_service.login_throttle.record_failure(client_ip, f"claim:{norm_key}")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except auth_service.AuthValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except auth_service.AuthInvalidCredentialsError as exc:
        auth_service.login_throttle.record_failure(client_ip, f"claim:{norm_key}")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))

    auth_service.login_throttle.record_success(client_ip, f"claim:{norm_key}")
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
