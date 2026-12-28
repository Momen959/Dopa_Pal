"""FastAPI authentication dependencies (Flow 7a — SRS v1.4 FR-ACC-01, 02, 04, 10).

Every protected REST route injects `current_user: User = Depends(get_current_user)` and scopes
every query and mutation strictly by `current_user.id`. Missing, invalid, expired, or revoked
tokens are rejected with HTTP 401.
"""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header, HTTPException, WebSocket, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.auth import AccountSession
from app.models.user import User
from app.services import auth_service


def get_current_session(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> tuple[User, AccountSession]:
    """Resolve and validate the signed-in account & active session from `Authorization: Bearer <token>`."""
    resolved = auth_service.resolve_session_user(db, authorization)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required or session expired/revoked.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return resolved


def get_current_user(
    ctx: tuple[User, AccountSession] = Depends(get_current_session),
) -> User:
    """Return the authenticated `User` account for the current request (FR-ACC-01, FR-ACC-02)."""
    return ctx[0]


def require_server_storage(
    user: User = Depends(get_current_user),
) -> User:
    """FR-ACC-07 & NFR-PRIV-05: refuse persisting person data on the server when `storage_mode == 'device'`."""
    if user.storage_mode == "device":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This account uses local device storage (FR-ACC-07). The server refuses to persist tasks, "
                "blocks, drafts, day records, profile fields, or chat messages; use /api/v1/local-compute/* "
                "for stateless server compute and save records in your encrypted device database."
            ),
        )
    return user


def resolve_ws_user(websocket: WebSocket, db: Session) -> Optional[User]:
    """Authenticate a WebSocket connection via `?token=` query param or `Authorization: Bearer` header."""
    raw = websocket.query_params.get("token") or websocket.headers.get("authorization")
    resolved = auth_service.resolve_session_user(db, raw)
    return resolved[0] if resolved else None
