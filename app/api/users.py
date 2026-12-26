"""RBAC User Management & Audit Log API (Administrator-only when auth is enabled)."""

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import AuthAuditLog, User, UserSession
from app.services import auth as auth_service

router = APIRouter(prefix="/api/users", tags=["Users & RBAC"])

UserRole = Literal["admin", "operator", "viewer"]


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=10, max_length=128)
    display_name: str | None = Field(default=None, max_length=120)
    role: UserRole = "operator"
    site_scoped: bool = True


class UserPatchRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    role: UserRole | None = None
    is_active: bool | None = None


def _serialize_user(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name or u.username,
        "role": u.role,
        "is_active": u.is_active,
        "site_scoped": bool(u.site_scoped),
        "global_access": u.role == "admin" or not u.site_scoped,
        "locked_until": u.locked_until.isoformat() if u.locked_until else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


def _actor_username(request: Request) -> str:
    auth_user = getattr(request.state, "auth_user", None)
    if isinstance(auth_user, dict) and auth_user.get("username"):
        return str(auth_user["username"])
    return "admin"


@router.get("")
def list_users(db: Session = Depends(get_db)):
    rows = list(db.scalars(select(User).order_by(User.id.asc())))
    return {"total": len(rows), "users": [_serialize_user(u) for u in rows]}


@router.post("", status_code=201)
def create_user(payload: UserCreateRequest, request: Request, db: Session = Depends(get_db)):
    try:
        username = auth_service.validate_username(payload.username)
        auth_service.validate_password_strength(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    user = User(
        username=username,
        display_name=(payload.display_name or "").strip() or username,
        password_hash=auth_service.hash_password(payload.password),
        role=payload.role,
        is_active=True,
        site_scoped=payload.site_scoped,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username already exists") from None

    db.add(
        AuthAuditLog(
            user_id=user.id,
            username=username,
            event_type="rbac_user_created",
            ip_address=auth_service.get_client_ip(request),
            user_agent=auth_service.get_user_agent(request),
            detail=f"role={payload.role} by={_actor_username(request)}",
        )
    )
    db.commit()
    db.refresh(user)
    return {"user": _serialize_user(user)}


@router.patch("/{user_id}")
def update_user(
    user_id: int,
    payload: UserPatchRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    # Prevent locking out the last active administrator
    will_lose_admin = (
        user.role == "admin"
        and user.is_active
        and ((payload.role is not None and payload.role != "admin") or payload.is_active is False)
    )
    if will_lose_admin:
        active_admins = int(
            db.scalar(
                select(func.count(User.id)).where(
                    User.role == "admin",
                    User.is_active.is_(True),
                )
            )
            or 0
        )
        if active_admins <= 1:
            raise HTTPException(
                status_code=409,
                detail="Cannot demote or disable the last active administrator",
            )

    changes: list[str] = []
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip() or user.username
        changes.append("display_name")
    if payload.role is not None and payload.role != user.role:
        changes.append(f"role:{user.role}->{payload.role}")
        user.role = payload.role
    if payload.is_active is not None and payload.is_active != user.is_active:
        changes.append(f"is_active:{user.is_active}->{payload.is_active}")
        user.is_active = payload.is_active

    # Revoke active sessions if deactivated or role changed
    if payload.is_active is False or payload.role is not None:
        now = datetime.now(timezone.utc)
        sessions = db.scalars(
            select(UserSession).where(
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
            )
        )
        for sess in sessions:
            sess.revoked_at = now

    db.add(
        AuthAuditLog(
            user_id=user.id,
            username=user.username,
            event_type="rbac_user_updated",
            ip_address=auth_service.get_client_ip(request),
            user_agent=auth_service.get_user_agent(request),
            detail=f"{','.join(changes) or 'no_change'} by={_actor_username(request)}",
        )
    )
    db.commit()
    db.refresh(user)
    return {"user": _serialize_user(user)}


@router.get("/audit")
def list_auth_audit(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    total = int(db.scalar(select(func.count(AuthAuditLog.id))) or 0)
    rows = list(
        db.scalars(
            select(AuthAuditLog)
            .order_by(AuthAuditLog.created_at.desc(), AuthAuditLog.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    return {
        "total": total,
        "entries": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "username": r.username,
                "event_type": r.event_type,
                "ip_address": r.ip_address,
                "details": r.detail,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }
