"""Web UI authentication, initial admin setup, and session management API."""
from datetime import datetime, timezone
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Security
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.auth import AuthAuditLog, User, UserSession
from app.security import is_valid_api_key, key_header, login_rate_limiter
from app.services import auth as auth_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


class SetupRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=10, max_length=128)
    display_name: str | None = Field(default=None, max_length=120)
    setup_token: str | None = Field(default=None, max_length=256)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)
    remember_me: bool = False


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=10, max_length=128)


def _serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or user.username,
        "role": user.role,
        "password_changed_at": user.password_changed_at.isoformat(),
    }


def _set_auth_cookies(
    response: Response,
    request: Request,
    *,
    raw_token: str,
    csrf_token: str,
    remember_me: bool,
) -> None:
    max_age = (
        settings.session_remember_days * 86400
        if remember_me
        else settings.session_ttl_hours * 3600
    )
    secure = auth_service.is_https_request(request)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        samesite="lax",
        secure=secure,
        path="/",
    )


def _clear_auth_cookies(response: Response, request: Request) -> None:
    secure = auth_service.is_https_request(request)
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path="/",
        httponly=False,
        samesite="lax",
        secure=secure,
    )


def _require_session(
    request: Request,
    db: Session = Depends(get_db),
    *,
    check_csrf: bool = False,
) -> tuple[User, UserSession]:
    raw_token = request.cookies.get(settings.session_cookie_name)
    resolved = auth_service.resolve_session_from_token(db, raw_token)
    if resolved is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user, session = resolved
    if check_csrf:
        if not auth_service.verify_csrf(session, request.headers.get("X-CSRF-Token")):
            raise HTTPException(status_code=403, detail="CSRF token missing or invalid")
    return user, session


@router.get("/status")
def auth_status(request: Request, response: Response, db: Session = Depends(get_db)):
    needs_setup = auth_service.user_count(db) == 0
    setup_requires_token = bool(
        needs_setup and (settings.api_auth_enabled or settings.auth_bootstrap_token)
    )
    raw_token = request.cookies.get(settings.session_cookie_name)
    resolved = auth_service.resolve_session_from_token(db, raw_token, touch=False)
    if resolved is None:
        pre_csrf = request.cookies.get(settings.csrf_cookie_name) or secrets.token_urlsafe(24)
        response.set_cookie(
            key=settings.csrf_cookie_name,
            value=pre_csrf,
            httponly=False,
            samesite="lax",
            secure=auth_service.is_https_request(request),
            path="/",
        )
        return {
            "api_auth_enabled": settings.api_auth_enabled,
            "needs_setup": needs_setup,
            "setup_requires_token": setup_requires_token,
            "authenticated": False,
            "user": None,
            "csrf_token": pre_csrf,
        }
    user, session = resolved
    return {
        "api_auth_enabled": settings.api_auth_enabled,
        "needs_setup": False,
        "setup_requires_token": False,
        "authenticated": True,
        "user": _serialize_user(user),
        "csrf_token": session.csrf_token,
        "session_expires_at": session.expires_at.isoformat(),
        "remember_me": session.remember_me,
    }


@router.post("/setup", status_code=201)
def setup_initial_admin(
    payload: SetupRequest,
    request: Request,
    response: Response,
    key: str | None = Security(key_header),
    db: Session = Depends(get_db),
):
    ip = auth_service.get_client_ip(request)
    allowed, retry_after = login_rate_limiter.check(
        f"setup:{ip}",
        settings.auth_login_rate_limit_requests,
        settings.auth_login_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many setup attempts",
            headers={"Retry-After": str(retry_after)},
        )
    if not is_valid_api_key(key) and not auth_service.verify_pre_auth_csrf(request):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid")
    if not auth_service.verify_setup_authorization(payload.setup_token, key):
        raise HTTPException(
            status_code=403,
            detail="Initial setup requires a valid bootstrap token or API key",
        )

    auth_service.acquire_setup_lock(db)
    if auth_service.user_count(db) > 0:
        raise HTTPException(status_code=409, detail="Initial administrator setup already completed")

    ua = auth_service.get_user_agent(request)
    try:
        user = auth_service.create_initial_admin(
            db,
            username=payload.username,
            password=payload.password,
            display_name=payload.display_name,
            ip_address=ip,
            user_agent=ua,
        )
        session, raw_token = auth_service.create_session(
            db,
            user=user,
            remember_me=False,
            ip_address=ip,
            user_agent=ua,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Initial administrator setup already completed") from None
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _set_auth_cookies(
        response,
        request,
        raw_token=raw_token,
        csrf_token=session.csrf_token,
        remember_me=False,
    )
    return {
        "user": _serialize_user(user),
        "csrf_token": session.csrf_token,
        "session_expires_at": session.expires_at.isoformat(),
    }


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    key: str | None = Security(key_header),
    db: Session = Depends(get_db),
):
    ip = auth_service.get_client_ip(request)
    ua = auth_service.get_user_agent(request)
    clean_username = payload.username.strip().lower()

    if not is_valid_api_key(key) and not auth_service.verify_pre_auth_csrf(request):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid")

    allowed_ip, retry_ip = login_rate_limiter.check(
        f"login-ip:{ip}",
        settings.auth_login_rate_limit_requests,
        settings.auth_login_rate_limit_window_seconds,
    )
    allowed_user, retry_user = login_rate_limiter.check(
        f"login-user:{ip}:{clean_username}",
        settings.auth_login_rate_limit_requests,
        settings.auth_login_rate_limit_window_seconds,
    )
    if not allowed_ip or not allowed_user:
        retry_after = max(retry_ip, retry_user)
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    user, err = auth_service.authenticate_user(
        db,
        username=clean_username,
        password=payload.password,
        ip_address=ip,
        user_agent=ua,
    )
    if user is None:
        db.commit()
        status_code = 423 if err and "locked" in err.lower() else 401
        raise HTTPException(status_code=status_code, detail=err or "Invalid username or password")

    # Prevent session fixation by revoking any previous session cookie on login
    auth_service.revoke_session_token(db, request.cookies.get(settings.session_cookie_name))
    auth_service.cleanup_expired_sessions(db)

    session, raw_token = auth_service.create_session(
        db,
        user=user,
        remember_me=payload.remember_me,
        ip_address=ip,
        user_agent=ua,
    )
    auth_service.record_auth_audit(
        db,
        "login_success",
        username=user.username,
        user_id=user.id,
        session_id=session.id,
        ip_address=ip,
        user_agent=ua,
        detail="remember_me=true" if payload.remember_me else "remember_me=false",
    )
    db.commit()
    _set_auth_cookies(
        response,
        request,
        raw_token=raw_token,
        csrf_token=session.csrf_token,
        remember_me=payload.remember_me,
    )
    return {
        "user": _serialize_user(user),
        "csrf_token": session.csrf_token,
        "session_expires_at": session.expires_at.isoformat(),
        "remember_me": session.remember_me,
    }


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    raw_token = request.cookies.get(settings.session_cookie_name)
    resolved = auth_service.resolve_session_from_token(db, raw_token, touch=False)
    if resolved is not None:
        user, session = resolved
        if not auth_service.verify_csrf(session, request.headers.get("X-CSRF-Token")):
            raise HTTPException(status_code=403, detail="CSRF token missing or invalid")
        session.revoked_at = datetime.now(timezone.utc)
        auth_service.record_auth_audit(
            db,
            "logout",
            username=user.username,
            user_id=user.id,
            session_id=session.id,
            ip_address=auth_service.get_client_ip(request),
            user_agent=auth_service.get_user_agent(request),
            detail="User logged out",
        )
        db.commit()
    _clear_auth_cookies(response, request)
    next_csrf = secrets.token_urlsafe(24)
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=next_csrf,
        httponly=False,
        samesite="lax",
        secure=auth_service.is_https_request(request),
        path="/",
    )
    return {"status": "logged_out", "csrf_token": next_csrf}


@router.get("/me")
def get_me(request: Request, db: Session = Depends(get_db)):
    user, session = _require_session(request, db, check_csrf=False)
    return {
        "user": _serialize_user(user),
        "csrf_token": session.csrf_token,
        "session_id": str(session.id),
        "session_expires_at": session.expires_at.isoformat(),
        "remember_me": session.remember_me,
    }


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user, session = _require_session(request, db, check_csrf=True)
    if not auth_service.verify_password(user.password_hash, payload.current_password):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    try:
        auth_service.validate_password_strength(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    now = datetime.now(timezone.utc)
    user.password_hash = auth_service.hash_password(payload.new_password)
    user.password_changed_at = now
    user.updated_at = now

    revoked = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user.id,
            UserSession.id != session.id,
            UserSession.revoked_at.is_(None),
        )
        .update({"revoked_at": now}, synchronize_session=False)
    )
    auth_service.record_auth_audit(
        db,
        "password_changed",
        username=user.username,
        user_id=user.id,
        session_id=session.id,
        ip_address=auth_service.get_client_ip(request),
        user_agent=auth_service.get_user_agent(request),
        detail=f"Password updated; {revoked} other session(s) revoked",
    )
    db.commit()
    return {"status": "password_updated", "revoked_other_sessions": int(revoked)}


@router.get("/sessions")
def list_sessions(request: Request, db: Session = Depends(get_db)):
    user, current_session = _require_session(request, db, check_csrf=False)
    now = datetime.now(timezone.utc)
    rows = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
        .order_by(UserSession.last_seen_at.desc())
        .all()
    )
    return {
        "sessions": [
            {
                "id": str(item.id),
                "ip_address": item.ip_address,
                "user_agent": item.user_agent,
                "remember_me": item.remember_me,
                "created_at": item.created_at.isoformat(),
                "last_seen_at": item.last_seen_at.isoformat(),
                "expires_at": item.expires_at.isoformat(),
                "is_current": item.id == current_session.id,
            }
            for item in rows
        ]
    }


@router.post("/sessions/revoke-others")
def revoke_other_sessions(request: Request, db: Session = Depends(get_db)):
    user, current_session = _require_session(request, db, check_csrf=True)
    now = datetime.now(timezone.utc)
    revoked = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user.id,
            UserSession.id != current_session.id,
            UserSession.revoked_at.is_(None),
        )
        .update({"revoked_at": now}, synchronize_session=False)
    )
    auth_service.record_auth_audit(
        db,
        "sessions_revoked_all",
        username=user.username,
        user_id=user.id,
        session_id=current_session.id,
        ip_address=auth_service.get_client_ip(request),
        user_agent=auth_service.get_user_agent(request),
        detail=f"Revoked {revoked} other session(s)",
    )
    db.commit()
    return {"revoked_count": int(revoked)}


@router.delete("/sessions/{session_id}")
def revoke_session(
    session_id: UUID,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    user, current_session = _require_session(request, db, check_csrf=True)
    target = (
        db.query(UserSession)
        .filter(
            UserSession.id == session_id,
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
        )
        .first()
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Session not found")
    target.revoked_at = datetime.now(timezone.utc)
    auth_service.record_auth_audit(
        db,
        "session_revoked",
        username=user.username,
        user_id=user.id,
        session_id=target.id,
        ip_address=auth_service.get_client_ip(request),
        user_agent=auth_service.get_user_agent(request),
        detail="Session revoked by user",
    )
    db.commit()
    if target.id == current_session.id:
        _clear_auth_cookies(response, request)
    return {"status": "revoked", "session_id": str(target.id), "revoked_current": target.id == current_session.id}


@router.get("/audit")
def list_auth_audit(
    request: Request,
    limit: int = 50,
    key: str | None = Security(key_header),
    db: Session = Depends(get_db),
):
    if not is_valid_api_key(key):
        user, _session = _require_session(request, db, check_csrf=False)
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Admin role required")
    bounded = max(1, min(limit, 200))
    rows = (
        db.query(AuthAuditLog)
        .order_by(AuthAuditLog.created_at.desc(), AuthAuditLog.id.desc())
        .limit(bounded)
        .all()
    )
    return {
        "events": [
            {
                "id": item.id,
                "event_type": item.event_type,
                "username": item.username,
                "ip_address": item.ip_address,
                "detail": item.detail,
                "created_at": item.created_at.isoformat(),
            }
            for item in rows
        ]
    }
