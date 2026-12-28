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
import hmac
import logging
import os
import re
import secrets
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable, Optional

from argon2 import PasswordHasher, Type as Argon2Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy.orm import Session

from app.models.auth import AccountCredential, AccountSession
from app.models.user import User

logger = logging.getLogger(__name__)

# Explicit Argon2id parameters (reported verbatim per Flow 7a specification)
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST = 65536  # 64 MiB
ARGON2_PARALLELISM = 4
ARGON2_HASH_LEN = 32
ARGON2_SALT_LEN = 16
ARGON2_TYPE = Argon2Type.ID

SESSION_DEFAULT_TTL_HOURS = 24 * 14  # 14 days
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256

# Explicit login throttling parameters (sliding window, applied BEFORE Argon2id)
LOGIN_THROTTLE_WINDOW_SECONDS = 300  # 5 minutes
LOGIN_THROTTLE_MAX_EMAIL_ATTEMPTS = 5  # per account email (tight brute-force cap)
# Raised 10x (20 -> 200) so CGNAT mobile carriers (e.g. Egyptian telecoms sharing one public IP
# across thousands of subscribers) cannot trigger neighbourhood login lockouts.
LOGIN_THROTTLE_MAX_IP_ATTEMPTS = 200  # per client IP across all accounts

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_HAS_LETTER_RE = re.compile(r"[A-Za-z\u0600-\u06FF]")
_HAS_DIGIT_RE = re.compile(r"\d")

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


class AuthClaimGateError(AuthError):
    """Raised when /auth/claim-migrated is attempted from a non-localhost/proxied host without the one-time token."""


class AuthRateLimitError(AuthError):
    """Raised when login/claim failure throttling blocks further attempts (HTTP 429)."""

    def __init__(self, message: str, retry_after_seconds: int):
        super().__init__(message)
        self.retry_after_seconds = max(1, int(retry_after_seconds))


class LoginThrottle:
    """Sliding-window rate limiter bounding failed login & claim attempts.

    Uses Redis sorted sets (`REDIS_URL`) when reachable so multiple API workers share one
    exact attempt budget. Falls back to a lock-protected in-process store only when Redis
    is unavailable (logging an explicit single-worker warning).

    Checked BEFORE Argon2id hashing so throttled callers cannot burn CPU or brute-force passwords.
    """

    def __init__(
        self,
        *,
        window_seconds: int = LOGIN_THROTTLE_WINDOW_SECONDS,
        max_email_attempts: int = LOGIN_THROTTLE_MAX_EMAIL_ATTEMPTS,
        max_ip_attempts: int = LOGIN_THROTTLE_MAX_IP_ATTEMPTS,
        clock: Callable[[], float] = time.time,
        redis_url: Optional[str] = None,
        redis_client: Optional[Any] = None,
        key_prefix: str = "dopapal:auth:throttle",
    ) -> None:
        self.window_seconds = window_seconds
        self.max_email_attempts = max_email_attempts
        self.max_ip_attempts = max_ip_attempts
        self._clock = clock
        self._key_prefix = key_prefix
        self._lock = threading.Lock()
        self._email_buckets: dict[str, deque[float]] = {}
        self._ip_buckets: dict[str, deque[float]] = {}
        self._redis_url = redis_url
        self._redis_client = redis_client
        self._redis_unavailable_until = 0.0
        self._warned_fallback = False

    def _get_redis(self) -> Optional[Any]:
        if self._redis_client is not None:
            return self._redis_client
        now_m = time.monotonic()
        if now_m < self._redis_unavailable_until:
            return None
        url = (self._redis_url if self._redis_url is not None else os.getenv("REDIS_URL", "")).strip()
        if not url:
            self._redis_unavailable_until = now_m + 30.0
            return None
        try:
            import redis as _redis_mod

            client = _redis_mod.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=0.25,
                socket_timeout=0.25,
            )
            client.ping()
            self._redis_client = client
            return client
        except Exception as exc:
            self._redis_unavailable_until = now_m + 30.0
            if not self._warned_fallback:
                self._warned_fallback = True
                logger.warning(
                    "LoginThrottle Redis unavailable (%s); falling back to in-process single-worker throttling. "
                    "Run single-worker or provide REDIS_URL so multi-worker deployments share one budget.",
                    exc,
                )
            return None

    @property
    def backend_name(self) -> str:
        return "redis" if self._get_redis() is not None else "in_memory_single_process"

    def _redis_key(self, scope: str, raw_value: str) -> str:
        digest = hashlib.sha256(raw_value.encode("utf-8")).hexdigest()[:32]
        return f"{self._key_prefix}:{scope}:{digest}"

    def _prune(self, dq: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while dq and dq[0] <= cutoff:
            dq.popleft()

    def _check_redis(self, r: Any, ip_key: str, email_key: str, now: float) -> None:
        cutoff = now - self.window_seconds
        checks: list[tuple[str, str, int, str]] = []
        if email_key:
            checks.append((
                "account",
                self._redis_key("email", email_key),
                self.max_email_attempts,
                "Too many failed authentication attempts for this account. Please try again later.",
            ))
        checks.append((
            "ip",
            self._redis_key("ip", ip_key),
            self.max_ip_attempts,
            "Too many failed authentication attempts from this client. Please try again later.",
        ))

        for scope, rkey, limit, message in checks:
            r.zremrangebyscore(rkey, "-inf", cutoff)
            count = int(r.zcard(rkey))
            if count >= limit:
                oldest = r.zrange(rkey, 0, 0, withscores=True)
                oldest_ts = float(oldest[0][1]) if oldest else now
                retry_after = int(max(1.0, (oldest_ts + self.window_seconds) - now))
                logger.warning(
                    "Login throttle lockout triggered: backend=redis scope=%s client_ip=%s retry_after=%ds attempts=%d window=%ds",
                    scope,
                    ip_key,
                    retry_after,
                    count,
                    self.window_seconds,
                )
                raise AuthRateLimitError(message, retry_after_seconds=retry_after)

    def check(self, client_ip: str, email: Optional[str] = None) -> None:
        """Raise `AuthRateLimitError` (with `retry_after_seconds`) if client_ip or email is throttled."""
        now = self._clock()
        ip_key = (client_ip or "unknown").strip().lower()
        email_key = (email or "").strip().lower()

        r = self._get_redis()
        if r is not None:
            try:
                self._check_redis(r, ip_key, email_key, now)
                return
            except AuthRateLimitError:
                raise
            except Exception:
                self._redis_client = None
                self._redis_unavailable_until = time.monotonic() + 10.0

        with self._lock:
            if email_key:
                dq_e = self._email_buckets.get(email_key)
                if dq_e is not None:
                    self._prune(dq_e, now)
                    if len(dq_e) >= self.max_email_attempts:
                        retry_after = int(max(1.0, (dq_e[0] + self.window_seconds) - now))
                        logger.warning(
                            "Login throttle lockout triggered: backend=in_memory scope=account client_ip=%s retry_after=%ds attempts=%d window=%ds",
                            ip_key,
                            retry_after,
                            len(dq_e),
                            self.window_seconds,
                        )
                        raise AuthRateLimitError(
                            "Too many failed authentication attempts for this account. Please try again later.",
                            retry_after_seconds=retry_after,
                        )
            dq_ip = self._ip_buckets.get(ip_key)
            if dq_ip is not None:
                self._prune(dq_ip, now)
                if len(dq_ip) >= self.max_ip_attempts:
                    retry_after = int(max(1.0, (dq_ip[0] + self.window_seconds) - now))
                    logger.warning(
                        "Login throttle lockout triggered: backend=in_memory scope=ip client_ip=%s retry_after=%ds attempts=%d window=%ds",
                        ip_key,
                        retry_after,
                        len(dq_ip),
                        self.window_seconds,
                    )
                    raise AuthRateLimitError(
                        "Too many failed authentication attempts from this client. Please try again later.",
                        retry_after_seconds=retry_after,
                    )

    def record_failure(self, client_ip: str, email: Optional[str] = None) -> None:
        now = self._clock()
        ip_key = (client_ip or "unknown").strip().lower()
        email_key = (email or "").strip().lower()

        r = self._get_redis()
        if r is not None:
            try:
                member = f"{now:.6f}:{secrets.token_hex(6)}"
                cutoff = now - self.window_seconds
                pipe = r.pipeline()
                if email_key:
                    ek = self._redis_key("email", email_key)
                    pipe.zremrangebyscore(ek, "-inf", cutoff)
                    pipe.zadd(ek, {member: now})
                    pipe.expire(ek, self.window_seconds + 5)
                ik = self._redis_key("ip", ip_key)
                pipe.zremrangebyscore(ik, "-inf", cutoff)
                pipe.zadd(ik, {member: now})
                pipe.expire(ik, self.window_seconds + 5)
                pipe.execute()
                return
            except Exception:
                self._redis_client = None
                self._redis_unavailable_until = time.monotonic() + 10.0

        with self._lock:
            if email_key:
                dq_e = self._email_buckets.setdefault(email_key, deque())
                self._prune(dq_e, now)
                dq_e.append(now)
            dq_ip = self._ip_buckets.setdefault(ip_key, deque())
            self._prune(dq_ip, now)
            dq_ip.append(now)

    def record_success(self, client_ip: str, email: Optional[str] = None) -> None:
        email_key = (email or "").strip().lower()
        r = self._get_redis()
        if r is not None and email_key:
            try:
                r.delete(self._redis_key("email", email_key))
            except Exception:
                pass
        with self._lock:
            if email_key:
                self._email_buckets.pop(email_key, None)

    def reset(self) -> None:
        r = self._get_redis()
        if r is not None:
            try:
                keys = list(r.scan_iter(match=f"{self._key_prefix}:*"))
                if keys:
                    r.delete(*keys)
            except Exception:
                pass
        with self._lock:
            self._email_buckets.clear()
            self._ip_buckets.clear()


login_throttle = LoginThrottle()

# One-time startup claim token state (ONLY its SHA-256 digest is retained in memory)
_CLAIM_TOKEN_LOCK = threading.Lock()
_MIGRATION_CLAIM_TOKEN_HASH: Optional[str] = None


def initialize_migration_claim_token(db: Session) -> Optional[str]:
    """If an unclaimed migrated account exists, generate a one-time startup claim token and log it once.

    Returns the raw token ONLY to the startup caller / test harness (NEVER exposed over HTTP).
    Honors `DOPAPAL_MIGRATION_CLAIM_TOKEN` env var if explicitly configured.
    """
    global _MIGRATION_CLAIM_TOKEN_HASH
    unclaimed = get_unclaimed_migrated_account(db)
    if unclaimed is None:
        with _CLAIM_TOKEN_LOCK:
            _MIGRATION_CLAIM_TOKEN_HASH = None
        return None

    raw = (os.getenv("DOPAPAL_MIGRATION_CLAIM_TOKEN") or "").strip() or f"dp_claim_{secrets.token_urlsafe(24)}"
    digest = hash_session_token(raw)
    with _CLAIM_TOKEN_LOCK:
        _MIGRATION_CLAIM_TOKEN_HASH = digest

    logger.warning(
        "[DopaPal Migration] Unclaimed legacy account detected. One-time startup claim token: %s "
        "(required for non-localhost /api/v1/auth/claim-migrated; invalidated immediately upon claim).",
        raw,
    )
    return raw


def consume_migration_claim_token() -> None:
    """Invalidate the one-time startup claim token immediately after the migrated account is claimed."""
    global _MIGRATION_CLAIM_TOKEN_HASH
    with _CLAIM_TOKEN_LOCK:
        _MIGRATION_CLAIM_TOKEN_HASH = None


def is_direct_localhost(client_host: Optional[str], forwarded_headers_present: bool) -> bool:
    """Return True ONLY for a direct, non-proxied loopback connection unless token is explicitly forced."""
    if os.getenv("DOPAPAL_REQUIRE_CLAIM_TOKEN", "").strip().lower() in {"1", "true", "yes"}:
        return False
    if forwarded_headers_present:
        return False
    return (client_host or "").strip().lower() in _LOOPBACK_HOSTS


def verify_migration_claim_gate(
    *,
    client_host: Optional[str],
    forwarded_headers_present: bool,
    provided_claim_token: Optional[str],
) -> None:
    """Gate /auth/claim-migrated to direct non-proxied localhost OR valid one-time startup claim token."""
    if provided_claim_token and provided_claim_token.strip():
        candidate_hash = hash_session_token(provided_claim_token.strip())
        with _CLAIM_TOKEN_LOCK:
            expected_hash = _MIGRATION_CLAIM_TOKEN_HASH
        if expected_hash and hmac.compare_digest(candidate_hash, expected_hash):
            return
        raise AuthClaimGateError("Invalid or expired one-time migration claim token.")

    if is_direct_localhost(client_host, forwarded_headers_present):
        return

    raise AuthClaimGateError(
        "Claiming a migrated account from a non-localhost or proxied host requires the one-time startup claim token."
    )


def utcnow_naive() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def normalize_email(email: str) -> str:
    cleaned = (email or "").strip().lower()
    if not cleaned or len(cleaned) > 255 or not _EMAIL_RE.match(cleaned):
        raise AuthValidationError("A valid email address is required.")
    return cleaned


def validate_password(password: str, *, email: Optional[str] = None) -> str:
    """Enforce minimum password policy on registration and migrated-account claim (FR-ACC-14)."""
    if not isinstance(password, str) or not password.strip():
        raise AuthValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise AuthValidationError(f"Password is too long (max {MAX_PASSWORD_LENGTH} characters).")
    if not _HAS_LETTER_RE.search(password) or not _HAS_DIGIT_RE.search(password):
        raise AuthValidationError("Password must include at least one letter and one number.")
    if email:
        norm = email.strip().lower()
        local = norm.split("@")[0] if "@" in norm else norm
        if password.strip().lower() in {norm, local}:
            raise AuthValidationError("Password must not be the same as your email address.")
    return password


def hash_password(plain_password: str, *, email: Optional[str] = None) -> str:
    """Hash a plaintext password using Argon2id (FR-ACC-14: salted, non-recoverable)."""
    validate_password(plain_password, email=email)
    return _HASHER.hash(plain_password)


def verify_password(stored_hash: Optional[str], plain_password: str) -> bool:
    """Verify a password against an Argon2id PHC hash string.

    Hard-rejects NULL, empty, whitespace, or non-Argon2id hashes — never falls through.
    """
    if not isinstance(stored_hash, str) or not stored_hash.strip().startswith("$argon2id$"):
        return False
    if not isinstance(plain_password, str) or not plain_password:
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
    language: Optional[str] = None,
    detected_locale: Optional[str] = None,
    wake_time_pref: Optional[datetime.time] = None,
    session_label: Optional[str] = None,
) -> tuple[User, AccountSession, str]:
    """Create a real email+password account (FR-ACC-01, FR-ACC-14, FR-LOC-10, locked TBD-07)."""
    from app.services import locale_service

    norm_email = normalize_email(email)
    pw_hash = hash_password(password, email=norm_email)
    clean_name = (name or "").strip()[:255] or norm_email.split("@")[0]

    existing = db.query(User).filter(User.email == norm_email).first()
    if existing is not None:
        raise AuthConflictError("An account with that email already exists.")

    agreed_detected = locale_service.normalize_locale_code(detected_locale) or locale_service.normalize_locale_code(language) or "en"
    initial_lang = locale_service.normalize_locale_code(language) or agreed_detected

    now = utcnow_naive()
    user = User(
        email=norm_email,
        name=clean_name,
        language=initial_lang,
        spoken_language=initial_lang,
        locale_detected=agreed_detected,
        onboarding_completed_at=None,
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
    # Hard-reject any NULL / empty hash unconditionally — never fall through to verify_password
    if cred.hash is None or not str(cred.hash).strip():
        if cred.requires_password_setup:
            raise AuthPasswordSetupRequiredError(
                "This migrated account needs a password set first via /api/v1/auth/claim-migrated."
            )
        raise AuthInvalidCredentialsError("Invalid email or password.")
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
    pw_hash = hash_password(new_password, email=(new_email or norm_email))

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
    consume_migration_claim_token()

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
    from app.services import locale_service

    is_local = user.storage_mode == "device"
    eff_spoken = user.spoken_language or user.language
    return {
        "account_id": user.id,
        "email": user.email,
        "name": user.name,
        "language": user.language,
        "spoken_language": eff_spoken,
        "locale_detected": user.locale_detected or user.language,
        "direction": locale_service.voice_for_language(user.language)["direction"],
        "voice": locale_service.voice_for_language(eff_spoken),
        "onboarding_completed": user.onboarding_completed_at is not None,
        "onboarding_completed_at": user.onboarding_completed_at.isoformat() if user.onboarding_completed_at else None,
        "wake_time_pref": user.wake_time_pref.isoformat() if user.wake_time_pref else None,
        "state": user.state,
        "storage_mode": user.storage_mode,
        "storage_mode_chosen": user.storage_mode_chosen_at is not None,
        "storage_mode_chosen_at": user.storage_mode_chosen_at.isoformat() if user.storage_mode_chosen_at else None,
        "second_device_local_notice": (
            "This account stores its data only on the device where local storage was set up. "
            "Signing in on a second device starts empty unless you import an export file (FR-ACC-12)."
            if is_local
            else None
        ),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_used_at": user.last_used_at.isoformat() if user.last_used_at else None,
        "auth_method": cred.kind if cred else "password",
        "google_linked": bool(cred and cred.google_sub),
    }
