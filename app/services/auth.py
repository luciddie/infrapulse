"""Authentication, Argon2id password hashing, session management, and audit logging."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from ipaddress import ip_address, ip_network
import re
import secrets
from uuid import UUID

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerifyMismatchError
from fastapi import Request
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models.auth import AuthAuditLog, User, UserSession

_ph = PasswordHasher(type=Type.ID)
_DUMMY_HASH = _ph.hash("InfraPulse-Timing-Dummy-Password-99!")
_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,64}$")


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def validate_username(username: str) -> str:
    cleaned = username.strip().lower()
    if not _USERNAME_RE.match(cleaned):
        raise ValueError("Username must be 3-64 characters using letters, digits, ., _, or -")
    return cleaned


def validate_password_strength(password: str) -> None:
    if len(password) < 10 or len(password) > 128:
        raise ValueError("Password must be between 10 and 128 characters")
    if not any(ch.isalpha() for ch in password):
        raise ValueError("Password must contain at least one letter")
    if not any(ch.isdigit() or not ch.isalnum() for ch in password):
        raise ValueError("Password must contain at least one digit or symbol")


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def get_user_agent(request: Request) -> str | None:
    ua = request.headers.get("user-agent")
    return ua[:512] if ua else None


def is_trusted_proxy(client_host: str | None) -> bool:
    if not client_host or not settings.trusted_proxies.strip():
        return False
    try:
        addr = ip_address(client_host)
    except ValueError:
        return False
    for item in settings.trusted_proxies.split(","):
        raw = item.strip()
        if not raw:
            continue
        try:
            if addr in ip_network(raw, strict=False):
                return True
        except ValueError:
            continue
    return False


def is_https_request(request: Request) -> bool:
    if settings.session_cookie_secure is not None:
        return settings.session_cookie_secure
    if request.url.scheme == "https":
        return True
    client_host = request.client.host if request.client else None
    if is_trusted_proxy(client_host):
        proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        return proto == "https"
    return False


def verify_pre_auth_csrf(request: Request) -> bool:
    cookie_token = request.cookies.get(settings.csrf_cookie_name)
    header_token = request.headers.get("X-CSRF-Token")
    if not cookie_token or not header_token:
        return False
    return hmac.compare_digest(cookie_token.encode("utf-8"), header_token.encode("utf-8"))


def verify_setup_authorization(setup_token: str | None, api_key_header: str | None) -> bool:
    from app.security import is_valid_api_key

    if is_valid_api_key(api_key_header) or is_valid_api_key(setup_token):
        return True
    bootstrap = settings.auth_bootstrap_token.get_secret_value() if settings.auth_bootstrap_token else ""
    if bootstrap and setup_token and hmac.compare_digest(setup_token.encode("utf-8"), bootstrap.encode("utf-8")):
        return True
    if settings.api_auth_enabled or bootstrap:
        return False
    return True


def acquire_setup_lock(db: Session) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(918273645)"))


def cleanup_expired_sessions(db: Session) -> int:
    now = datetime.now(timezone.utc)
    revoked_cutoff = now - timedelta(days=7)
    deleted = (
        db.query(UserSession)
        .filter(
            (UserSession.expires_at < now)
            | ((UserSession.revoked_at.is_not(None)) & (UserSession.revoked_at < revoked_cutoff))
        )
        .delete(synchronize_session=False)
    )
    return int(deleted or 0)


def revoke_session_token(db: Session, raw_token: str | None) -> None:
    if not raw_token:
        return
    token_hash = hash_session_token(raw_token)
    now = datetime.now(timezone.utc)
    (
        db.query(UserSession)
        .filter(UserSession.token_hash == token_hash, UserSession.revoked_at.is_(None))
        .update({"revoked_at": now}, synchronize_session=False)
    )


def record_auth_audit(
    db: Session,
    event_type: str,
    *,
    username: str | None = None,
    user_id: int | None = None,
    session_id: UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    detail: str | None = None,
) -> AuthAuditLog:
    entry = AuthAuditLog(
        event_type=event_type,
        username=username,
        user_id=user_id,
        session_id=session_id,
        ip_address=ip_address,
        user_agent=user_agent,
        detail=detail[:255] if detail else None,
    )
    db.add(entry)
    return entry


def user_count(db: Session) -> int:
    return int(db.query(func.count(User.id)).scalar() or 0)


def get_user_by_username(db: Session, username: str) -> User | None:
    return db.query(User).filter(User.username == username.strip().lower()).first()


def create_initial_admin(
    db: Session,
    *,
    username: str,
    password: str,
    display_name: str | None,
    ip_address: str | None,
    user_agent: str | None,
) -> User:
    clean_username = validate_username(username)
    validate_password_strength(password)
    user = User(
        username=clean_username,
        display_name=display_name.strip()[:120] if display_name and display_name.strip() else clean_username,
        password_hash=hash_password(password),
        role="admin",
        is_active=True,
    )
    db.add(user)
    db.flush()
    record_auth_audit(
        db,
        "setup_admin",
        username=user.username,
        user_id=user.id,
        ip_address=ip_address,
        user_agent=user_agent,
        detail="Initial administrator account created",
    )
    return user


def create_session(
    db: Session,
    *,
    user: User,
    remember_me: bool,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[UserSession, str]:
    raw_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    ttl = (
        timedelta(days=settings.session_remember_days)
        if remember_me
        else timedelta(hours=settings.session_ttl_hours)
    )
    session = UserSession(
        user_id=user.id,
        token_hash=hash_session_token(raw_token),
        csrf_token=csrf_token,
        remember_me=remember_me,
        ip_address=ip_address,
        user_agent=user_agent,
        created_at=now,
        last_seen_at=now,
        expires_at=now + ttl,
    )
    db.add(session)
    db.flush()
    return session, raw_token


def authenticate_user(
    db: Session,
    *,
    username: str,
    password: str,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[User | None, str | None]:
    clean_username = username.strip().lower()
    user = get_user_by_username(db, clean_username)
    now = datetime.now(timezone.utc)

    if user is None:
        verify_password(_DUMMY_HASH, password)
        record_auth_audit(
            db,
            "login_failed",
            username=clean_username or None,
            ip_address=ip_address,
            user_agent=user_agent,
            detail="Unknown username",
        )
        return None, "Invalid username or password"

    if not user.is_active:
        verify_password(_DUMMY_HASH, password)
        record_auth_audit(
            db,
            "login_failed",
            username=user.username,
            user_id=user.id,
            ip_address=ip_address,
            user_agent=user_agent,
            detail="Account disabled",
        )
        return None, "Account is disabled"

    if user.locked_until and user.locked_until > now:
        record_auth_audit(
            db,
            "login_locked",
            username=user.username,
            user_id=user.id,
            ip_address=ip_address,
            user_agent=user_agent,
            detail="Account temporarily locked due to failed attempts",
        )
        return None, "Account temporarily locked due to too many failed attempts"

    if not verify_password(user.password_hash, password):
        user.failed_login_attempts += 1
        user.updated_at = now
        detail = f"Invalid password (attempt {user.failed_login_attempts})"
        if user.failed_login_attempts >= settings.auth_lockout_threshold:
            user.locked_until = now + timedelta(minutes=settings.auth_lockout_minutes)
            detail = f"Account locked for {settings.auth_lockout_minutes}m after {user.failed_login_attempts} failed attempts"
        record_auth_audit(
            db,
            "login_failed",
            username=user.username,
            user_id=user.id,
            ip_address=ip_address,
            user_agent=user_agent,
            detail=detail,
        )
        return None, "Invalid username or password"

    if _ph.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_attempts = 0
    user.locked_until = None
    user.updated_at = now
    return user, None


def resolve_session_from_token(
    db: Session,
    raw_token: str | None,
    *,
    touch: bool = True,
) -> tuple[User, UserSession] | None:
    if not raw_token:
        return None
    token_hash = hash_session_token(raw_token)
    now = datetime.now(timezone.utc)
    row = (
        db.query(UserSession, User)
        .join(User, UserSession.user_id == User.id)
        .filter(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            User.is_active.is_(True),
        )
        .first()
    )
    if row is None:
        return None
    session, user = row
    if touch and (now - session.last_seen_at) > timedelta(seconds=60):
        session.last_seen_at = now
        db.commit()
    return user, session


def verify_csrf(session: UserSession, header_token: str | None) -> bool:
    if not header_token:
        return False
    return hmac.compare_digest(session.csrf_token.encode("utf-8"), header_token.encode("utf-8"))
