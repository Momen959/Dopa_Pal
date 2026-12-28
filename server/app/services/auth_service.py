"""Flow 7a (Accounts, Sessions & Scoping) authentication service (SRS v1.4 FR-ACC-01, 02, 04, 10, 14; locked TBD-07).

Password hashing uses Argon2id (`argon2-cffi`) with explicit OWASP-compliant parameters:
- variant: Argon2id (`argon2.Type.ID`)
- time_cost: 3 iterations
- memory_cost: 65536 KiB (64 MiB)
- parallelism: 4 lanes
- hash_len: 32 bytes (256 bits)
- salt_len: 16 bytes (128 bits)

Session tokens are high-entropy opaque bearer strings (`dp_<32 random bytes urlsafe>`), stored ONLY
as SHA-256 hex digests in `account_sessions.token_hash`. Revocation sets `revoked_at` on the durable
row and every authenticated request verifies both `revoked_at IS NULL` and `expires_at > now`.
"""

from __future__ import annotations

import datetime
import hashlib
import re
import secrets
import uuid
from typing import Any, Optional

from argon2 import PasswordHasher, Type as Argon2Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy.orm import Session

from app.models.auth import AccountCredential, AccountSession
from app.models.user import User

# Explicit Argon2id parameters (reported verbatim per Flow 7a specification)
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST = 65536  # 64 MiB
ARGON2_PARALLELISM = 4
ARGON2_HASH_LEN = 32
ARGON2_SALT_LEN = 16
ARGON2_TYPE = Argon2Type.ID

SESSION_DEFAULT_TTL_HOURS = 24 * 14  # 14 days
MIN_PASSWORD_LENGTH = 8

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_HASHER = PasswordHasher(
    time_cost=ARGON2_TIME_COST,
    memory_cost=ARGON2_MEMORY_COST,
    parallelism=ARGON2_PARALLELISM,
    hash_len=ARGON2_HASH_LEN,
    salt_len=ARGON2_SALT_LEN,
    type=ARGON2_TYPE,
)


class AuthError(Exception):
    """Base authentication error."""


class AuthConflictError(AuthError):
    """Raised when registering an already-taken email or claiming an already-claimed account."""


class AuthValidationError(AuthError):
    """Raised on invalid email/password format."""


class AuthInvalidCredentialsError(AuthError):
    """Raised on unknown email or wrong password."""


class AuthPasswordSetupRequiredError(AuthError):
    """Raised when a pre-Flow-7 migrated account has not yet set its real Argon2id password."""


def utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def normalize_email(email: str) -> str:
    cleaned = (email or "").strip().lower()
    if not cleaned or len(cleaned) > 255 or not _EMAIL_RE.match(cleaned):
        raise AuthValidationError("A valid email address is required.")
    return cleaned


def validate_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise AuthValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > 256:
        raise AuthValidationError("Password is too long (max 256 characters).")
    return password


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id (FR-ACC-14: salted, non-recoverable)."""
    validate_password(plain_password)
    return _HASHER.hash(plain_password)


def verify_password(stored_hash: Optional[str], plain_password: str) -> bool:
    """Verify a password against an Argon2id PHC hash string."""
    if not stored_hash or not plain_password:
        return False
    try:
        return bool(_HASHER.verify(stored_hash, plain_password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def hash_session_token(raw_token: str) -> str:
    """Hash an opaque bearer token with SHA-256 before DB lookup/storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def extract_bearer_token(raw_header: Optional[str]) -> Optional[str]:
    if not raw_header:
        return None
    text = raw_header.strip()
    if text.lower().startswith("bearer "):
        text = text[7:].strip()
    return text or None


def create_session(
    db: Session,
    account_id: int,
    *,
    label: Optional[str] = None,
    ttl_hours: float = SESSION_DEFAULT_TTL_HOURS,
    now: Optional[datetime.datetime] = None,
) -> tuple[AccountSession, str]:
    """Issue a new expiring, revocable session token (FR-ACC-04)."""
    current = now or utcnow_naive()
    raw_token = f"dp_{secrets.token_urlsafe(32)}"
    tok_hash = hash_session_token(raw_token)
    sess = AccountSession(
        token_hash=tok_hash,
        account_id=account_id,
        session_id=str(uuid.uuid4()),
        label=(label or "desktop")[:120],
        issued_at=current,
        expires_at=current + datetime.timedelta(hours=max(0.001, float(ttl_hours))),
        revoked_at=None,
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return sess, raw_token


def resolve_session_user(
    db: Session,
    raw_token: Optional[str],
    *,
    now: Optional[datetime.datetime] = None,
) -> Optional[tuple[User, AccountSession]]:
    """Validate an opaque bearer token against `account_sessions`.

    Rejects missing, unknown, expired (`expires_at <= now`), or revoked (`revoked_at IS NOT NULL`)
    tokens, and accounts whose state is not `'active'`.
    """
    token = extract_bearer_token(raw_token)
    if not token:
        return None
    tok_hash = hash_session_token(token)
    sess = db.query(AccountSession).filter(AccountSession.token_hash == tok_hash).first()
    if sess is None:
        return None
    current = now or utcnow_naive()
    if sess.revoked_at is not None:
        return None
    if sess.expires_at is None or sess.expires_at <= current:
        return None
    user = db.query(User).filter(User.id == sess.account_id).first()
    if user is None or user.state != "active":
        return None
    return user, sess


def revoke_session_by_token(db: Session, raw_token: Optional[str]) -> bool:
    """FR-ACC-10: mark a session revoked so reusing its token is permanently refused."""
    token = extract_bearer_token(raw_token)
    if not token:
        return False
    tok_hash = hash_session_token(token)
    sess = db.query(AccountSession).filter(AccountSession.token_hash == tok_hash).first()
    if sess is None:
        return False
    if sess.revoked_at is None:
        sess.revoked_at = utcnow_naive()
        db.commit()
    return True


def revoke_session_by_id(db: Session, account_id: int, session_id: str) -> bool:
    """Revoke a specific session owned by `account_id` (returns False -> 404 if owned by another account)."""
    sess = (
        db.query(AccountSession)
        .filter(AccountSession.account_id == account_id, AccountSession.session_id == session_id)
        .first()
    )
    if sess is None:
        return False
    if sess.revoked_at is None:
        sess.revoked_at = utcnow_naive()
        db.commit()
    return True


def revoke_all_sessions(db: Session, account_id: int) -> int:
    now = utcnow_naive()
    rows = (
        db.query(AccountSession)
        .filter(AccountSession.account_id == account_id, AccountSession.revoked_at.is_(None))
        .all()
    )
    for row in rows:
        row.revoked_at = now
    db.commit()
    return len(rows)


def list_account_sessions(db: Session, account_id: int) -> list[dict[str, Any]]:
    now = utcnow_naive()
    rows = (
        db.query(AccountSession)
        .filter(AccountSession.account_id == account_id)
        .order_by(AccountSession.issued_at.desc())
        .all()
    )
    return [
        {
            "session_id": r.session_id,
            "label": r.label,
            "issued_at": r.issued_at.isoformat() if r.issued_at else None,
            "expires_at": r.expires_at.isoformat() if r.expires_at else None,
            "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
            "active": r.revoked_at is None and r.expires_at is not None and r.expires_at > now,
        }
        for r in rows
    ]


def register_account(
    db: Session,
    *,
    email: str,
    password: str,
    name: str,
    language: str = "en",
    wake_time_pref: Optional[datetime.time] = None,
    session_label: Optional[str] = None,
) -> tuple[User, AccountSession, str]:
    """Create a real email+password account (FR-ACC-01, FR-ACC-14, locked TBD-07)."""
    norm_email = normalize_email(email)
    pw_hash = hash_password(password)
    clean_name = (name or "").strip()[:255] or norm_email.split("@")[0]

    existing = db.query(User).filter(User.email == norm_email).first()
    if existing is not None:
        raise AuthConflictError("An account with that email already exists.")

    now = utcnow_naive()
    user = User(
        email=norm_email,
        name=clean_name,
        language=(language or "en").strip().lower()[:10],
        wake_time_pref=wake_time_pref or datetime.time(7, 30),
        state="active",
        storage_mode="server",
        created_at=now,
        last_used_at=now,
    )
    db.add(user)
    db.flush()

    cred = AccountCredential(
        account_id=user.id,
        kind="password",
        hash=pw_hash,
        google_sub=None,
        requires_password_setup=False,
        verified_at=None,
        updated_at=now,
    )
    db.add(cred)
    db.commit()
    db.refresh(user)

    sess, raw_token = create_session(db, user.id, label=session_label or "desktop")
    return user, sess, raw_token


def authenticate_password(
    db: Session,
    *,
    email: str,
    password: str,
    session_label: Optional[str] = None,
) -> tuple[User, AccountSession, str]:
    """Verify email + Argon2id password and issue an expiring session token."""
    norm_email = normalize_email(email)
    user = db.query(User).filter(User.email == norm_email).first()
    if user is None or user.state != "active":
        raise AuthInvalidCredentialsError("Invalid email or password.")

    cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
    if cred is None:
        raise AuthInvalidCredentialsError("Invalid email or password.")
    if cred.requires_password_setup and not cred.hash:
        raise AuthPasswordSetupRequiredError(
            "This migrated account needs a password set first via /api/v1/auth/claim-migrated."
        )
    if not verify_password(cred.hash, password):
        raise AuthInvalidCredentialsError("Invalid email or password.")

    # Transparently rehash if Argon2id parameters ever tighten
    if _HASHER.check_needs_rehash(cred.hash):
        cred.hash = _HASHER.hash(password)
        cred.updated_at = utcnow_naive()

    user.last_used_at = utcnow_naive()
    db.commit()
    db.refresh(user)

    sess, raw_token = create_session(db, user.id, label=session_label or "desktop")
    return user, sess, raw_token


def claim_migrated_account(
    db: Session,
    *,
    email: str,
    new_password: str,
    new_email: Optional[str] = None,
    name: Optional[str] = None,
    session_label: Optional[str] = None,
) -> tuple[User, AccountSession, str]:
    """One-time password setup for a pre-Flow-7 migrated account (`requires_password_setup=True, hash IS NULL`).

    Once claimed, this endpoint refuses all further calls for that account (`AuthConflictError`).
    """
    norm_email = normalize_email(email)
    pw_hash = hash_password(new_password)

    user = db.query(User).filter(User.email == norm_email, User.state == "active").first()
    if user is None:
        raise AuthInvalidCredentialsError("No unclaimed migrated account matches that email.")

    cred = db.query(AccountCredential).filter(AccountCredential.account_id == user.id).first()
    if cred is None or not cred.requires_password_setup or cred.hash is not None:
        raise AuthConflictError("Account has already completed password setup; sign in normally.")

    if new_email and new_email.strip():
        target_email = normalize_email(new_email)
        if target_email != user.email:
            if db.query(User).filter(User.email == target_email).first() is not None:
                raise AuthConflictError("That email is already used by another account.")
            user.email = target_email

    if name and name.strip():
        user.name = name.strip()[:255]

    now = utcnow_naive()
    cred.hash = pw_hash
    cred.requires_password_setup = False
    cred.updated_at = now
    user.last_used_at = now
    db.commit()
    db.refresh(user)

    sess, raw_token = create_session(db, user.id, label=session_label or "desktop")
    return user, sess, raw_token


def get_unclaimed_migrated_account(db: Session) -> Optional[User]:
    """Return the first pre-Flow-7 migrated account awaiting one-time password setup, if any."""
    cred = (
        db.query(AccountCredential)
        .filter(
            AccountCredential.requires_password_setup.is_(True),
            AccountCredential.hash.is_(None),
        )
        .first()
    )
    if cred is None:
        return None
    return db.query(User).filter(User.id == cred.account_id, User.state == "active").first()


def serialize_account(user: User, cred: Optional[AccountCredential] = None) -> dict[str, Any]:
    return {
        "account_id": user.id,
        "email": user.email,
        "name": user.name,
        "language": user.language,
        "wake_time_pref": user.wake_time_pref.isoformat() if user.wake_time_pref else None,
        "state": user.state,
        "storage_mode": user.storage_mode,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_used_at": user.last_used_at.isoformat() if user.last_used_at else None,
        "auth_method": cred.kind if cred else "password",
        "google_linked": bool(cred and cred.google_sub),
    }
