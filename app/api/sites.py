"""Multi-site management, summary metrics, and per-user site RBAC scope API."""

from __future__ import annotations

import re
from ipaddress import IPv4Network
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.auth import User
from app.models.device import Device
from app.models.incident import Incident
from app.models.integration_sdk import IntegrationConnection
from app.models.network_agent import NetworkAgent
from app.models.site import Site, UserSiteScope
from app.security import get_allowed_site_ids, require_admin

router = APIRouter(prefix="/api", tags=["sites"])


class SiteCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    code: str | None = Field(default=None, min_length=1, max_length=64)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    cidr_blocks: list[str] = Field(default_factory=list, max_length=32)
    sla_target_pct: float = Field(default=99.9, gt=0.0, le=100.0)
    contact_info: str | None = Field(default=None, max_length=255)
    status: Literal["active", "maintenance", "archived"] = "active"
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("cidr_blocks")
    @classmethod
    def validate_cidrs(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            net = IPv4Network(item.strip(), strict=False)
            cleaned.append(str(net))
        return cleaned


class SiteUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    cidr_blocks: list[str] | None = Field(default=None, max_length=32)
    sla_target_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    contact_info: str | None = Field(default=None, max_length=255)
    status: Literal["active", "maintenance", "archived"] | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("cidr_blocks")
    @classmethod
    def validate_cidrs(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [str(IPv4Network(item.strip(), strict=False)) for item in value]


class UserSiteScopesRequest(BaseModel):
    site_ids: list[int] = Field(default_factory=list, max_length=200)
    global_access: bool | None = None


def _make_code(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")[:56]
    return slug or "site"


def _serialize_site(site: Site) -> dict:
    return {
        "id": site.id,
        "site_uid": str(site.site_uid),
        "code": site.code,
        "name": site.name,
        "timezone": site.timezone,
        "cidr_blocks": list(site.cidr_blocks or []),
        "sla_target_pct": site.sla_target_pct,
        "contact_info": site.contact_info,
        "status": site.status,
        "notes": site.notes,
        "created_at": site.created_at.isoformat() if site.created_at else None,
        "updated_at": site.updated_at.isoformat() if site.updated_at else None,
    }


@router.get("/sites")
def list_sites(
    request: Request,
    status: Literal["active", "maintenance", "archived"] | None = Query(default=None),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    stmt = select(Site).order_by(Site.name.asc())
    if status is not None:
        stmt = stmt.where(Site.status == status)
    if allowed is not None:
        stmt = stmt.where(Site.id.in_(allowed))
    rows = list(db.scalars(stmt).all())
    return {"total": len(rows), "sites": [_serialize_site(s) for s in rows]}


@router.get("/sites/summary")
def sites_summary(
    request: Request,
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    stmt = select(Site).order_by(Site.name.asc())
    if allowed is not None:
        stmt = stmt.where(Site.id.in_(allowed))
    sites = list(db.scalars(stmt).all())
    site_ids = [s.id for s in sites]

    dev_counts: dict[int, dict[str, int]] = {sid: {"total": 0, "online": 0, "offline": 0, "unknown": 0} for sid in site_ids}
    inc_counts: dict[int, int] = {sid: 0 for sid in site_ids}
    agent_counts: dict[int, dict[str, int]] = {sid: {"total": 0, "online": 0} for sid in site_ids}
    int_counts: dict[int, int] = {sid: 0 for sid in site_ids}

    if site_ids:
        for sid, st, cnt in db.execute(
            select(Device.site_id, Device.status, func.count())
            .where(Device.site_id.in_(site_ids))
            .group_by(Device.site_id, Device.status)
        ).all():
            bucket = dev_counts.get(sid)
            if bucket is not None:
                bucket["total"] += int(cnt)
                if st in ("online", "offline", "unknown"):
                    bucket[st] += int(cnt)

        for sid, cnt in db.execute(
            select(Incident.site_id, func.count())
            .where(Incident.site_id.in_(site_ids), Incident.status == "open")
            .group_by(Incident.site_id)
        ).all():
            if sid in inc_counts:
                inc_counts[sid] = int(cnt)

        for sid, st, cnt in db.execute(
            select(NetworkAgent.site_id, NetworkAgent.status, func.count())
            .where(NetworkAgent.site_id.in_(site_ids))
            .group_by(NetworkAgent.site_id, NetworkAgent.status)
        ).all():
            bucket = agent_counts.get(sid)
            if bucket is not None:
                bucket["total"] += int(cnt)
                if st == "online":
                    bucket["online"] += int(cnt)

        for sid, cnt in db.execute(
            select(IntegrationConnection.site_id, func.count())
            .where(IntegrationConnection.site_id.in_(site_ids))
            .group_by(IntegrationConnection.site_id)
        ).all():
            if sid in int_counts:
                int_counts[sid] = int(cnt)

    items = []
    for s in sites:
        dc = dev_counts[s.id]
        ac = agent_counts[s.id]
        items.append(
            {
                **_serialize_site(s),
                "devices_total": dc["total"],
                "devices_online": dc["online"],
                "devices_offline": dc["offline"],
                "devices_unknown": dc["unknown"],
                "open_incidents": inc_counts[s.id],
                "agents_total": ac["total"],
                "agents_online": ac["online"],
                "integrations_total": int_counts[s.id],
            }
        )
    return {"total": len(items), "sites": items}


@router.post("/sites", status_code=201)
def create_site(
    payload: SiteCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    require_admin(request)
    code = _make_code(payload.code or payload.name)
    site = Site(
        code=code,
        name=payload.name.strip(),
        timezone=payload.timezone.strip(),
        cidr_blocks=payload.cidr_blocks,
        sla_target_pct=payload.sla_target_pct,
        contact_info=payload.contact_info.strip() if payload.contact_info else None,
        status=payload.status,
        notes=payload.notes,
    )
    db.add(site)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Site name or code already exists") from exc
    db.refresh(site)
    return _serialize_site(site)


@router.patch("/sites/{site_id}")
def update_site(
    site_id: int,
    payload: SiteUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    require_admin(request)
    site = db.get(Site, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail="Site not found")
    if payload.name is not None:
        site.name = payload.name.strip()
    if payload.timezone is not None:
        site.timezone = payload.timezone.strip()
    if payload.cidr_blocks is not None:
        site.cidr_blocks = payload.cidr_blocks
    if payload.sla_target_pct is not None:
        site.sla_target_pct = payload.sla_target_pct
    if payload.contact_info is not None:
        site.contact_info = payload.contact_info.strip() or None
    if payload.status is not None:
        site.status = payload.status
    if payload.notes is not None:
        site.notes = payload.notes
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Site name already exists") from exc
    db.refresh(site)
    return _serialize_site(site)


@router.delete("/sites/{site_id}")
def delete_site(
    site_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    require_admin(request)
    site = db.get(Site, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail="Site not found")
    db.delete(site)
    db.commit()
    return {"deleted": True, "id": site_id}


@router.get("/users/{user_id}/site-scopes")
def get_user_site_scopes(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    require_admin(request)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    site_ids = list(
        db.scalars(select(UserSiteScope.site_id).where(UserSiteScope.user_id == user_id)).all()
    )
    return {
        "user_id": user_id,
        "site_scoped": bool(user.site_scoped),
        "global_access": user.role == "admin" or not user.site_scoped,
        "site_ids": site_ids,
    }


@router.put("/users/{user_id}/site-scopes")
def set_user_site_scopes(
    user_id: int,
    payload: UserSiteScopesRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    require_admin(request)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.global_access is True:
        db.query(UserSiteScope).filter(UserSiteScope.user_id == user_id).delete()
        user.site_scoped = False
        db.commit()
        return {"user_id": user_id, "site_scoped": False, "global_access": True, "site_ids": []}
    unique_ids = sorted(set(payload.site_ids))
    if unique_ids:
        existing = set(db.scalars(select(Site.id).where(Site.id.in_(unique_ids))).all())
        if len(existing) != len(unique_ids):
            raise HTTPException(status_code=400, detail="One or more site_ids do not exist")
    db.query(UserSiteScope).filter(UserSiteScope.user_id == user_id).delete()
    for sid in unique_ids:
        db.add(UserSiteScope(user_id=user_id, site_id=sid))
    user.site_scoped = True
    db.commit()
    return {
        "user_id": user_id,
        "site_scoped": True,
        "global_access": user.role == "admin",
        "site_ids": unique_ids,
    }
