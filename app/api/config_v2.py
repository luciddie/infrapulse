"""Phase 4A Configuration Management v2 REST API."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.config_v2 import ConfigSnapshotV2
from app.models.device import Device
from app.security import ensure_site_access, get_allowed_site_ids
from app.services.config_v2 import (
    CONFIG_ADAPTERS,
    apply_config_v2_retention,
    capture_config_snapshot,
    compare_config_snapshots,
    serialize_snapshot,
)

router = APIRouter(prefix="/api/config-v2", tags=["Configuration Management v2"])


class CaptureSnapshotRequest(BaseModel):
    device_id: int = Field(..., ge=1)
    adapter: Literal["mikrotik", "origo", "generic"] = "generic"
    source: str = Field(default="mock", min_length=1, max_length=32)
    raw_text: str | None = Field(default=None, max_length=524288)


class RetentionRequest(BaseModel):
    keep_last: int = Field(default=5, ge=1, le=100)
    max_age_days: int = Field(default=90, ge=1, le=3650)
    site_id: int | None = Field(default=None, ge=1)


@router.get("/adapters")
def list_adapters():
    return {
        "adapters": [
            {"name": a.name, "display_name": a.display_name}
            for a in CONFIG_ADAPTERS.values()
        ]
    }


@router.get("/snapshots")
def list_snapshots(
    request: Request,
    response: Response,
    site_id: int | None = Query(default=None, ge=1),
    device_id: int | None = Query(default=None, ge=1),
    adapter: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(ConfigSnapshotV2)
    if site_id is not None:
        stmt = stmt.where(ConfigSnapshotV2.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(ConfigSnapshotV2.site_id.in_(allowed))
    if device_id is not None:
        stmt = stmt.where(ConfigSnapshotV2.device_id == device_id)
    if adapter:
        stmt = stmt.where(ConfigSnapshotV2.adapter == adapter)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(ConfigSnapshotV2.captured_at.desc(), ConfigSnapshotV2.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "snapshots": [serialize_snapshot(r, include_content=False) for r in rows],
    }


@router.post("/snapshots", status_code=201)
def create_snapshot(
    payload: CaptureSnapshotRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    dev = db.get(Device, payload.device_id)
    if dev is None:
        raise HTTPException(status_code=404, detail="Device not found")
    if dev.site_id is not None:
        ensure_site_access(request, db, dev.site_id)
    return capture_config_snapshot(
        db,
        device=dev,
        adapter_name=payload.adapter,
        source=payload.source,
        raw_text=payload.raw_text,
    )


@router.get("/compare")
def compare_snapshots(
    request: Request,
    response: Response,
    left_id: int = Query(..., ge=1),
    right_id: int = Query(..., ge=1),
    section: str | None = Query(default=None, max_length=120),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    left = db.get(ConfigSnapshotV2, left_id)
    right = db.get(ConfigSnapshotV2, right_id)
    if left is None or right is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    if left.site_id is not None:
        ensure_site_access(request, db, left.site_id)
    if right.site_id is not None:
        ensure_site_access(request, db, right.site_id)
    return compare_config_snapshots(left, right, section=section)


@router.get("/compare/export")
def export_diff_report(
    request: Request,
    response: Response,
    left_id: int = Query(..., ge=1),
    right_id: int = Query(..., ge=1),
    section: str | None = Query(default=None, max_length=120),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    left = db.get(ConfigSnapshotV2, left_id)
    right = db.get(ConfigSnapshotV2, right_id)
    if left is None or right is None:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    if left.site_id is not None:
        ensure_site_access(request, db, left.site_id)
    if right.site_id is not None:
        ensure_site_access(request, db, right.site_id)
    diff = compare_config_snapshots(left, right, section=section)
    report_text = "\n".join(
        [
            f"# InfraPulse Configuration Diff Report (Secrets Redacted)",
            f"# Left: v{left.version_number} ({left.sha256})",
            f"# Right: v{right.version_number} ({right.sha256})",
            f"# Section: {diff['section']}",
            f"# Summary: +{diff['summary']['added']} -{diff['summary']['removed']} ~{diff['summary']['modified']}",
            "",
            *diff["unified"],
        ]
    )
    return Response(
        content=report_text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="config-diff-{left_id}-vs-{right_id}.md"', "Cache-Control": "no-store"},
    )


@router.post("/retention")
def run_retention(
    payload: RetentionRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    if payload.site_id is not None:
        ensure_site_access(request, db, payload.site_id)
    deleted = apply_config_v2_retention(
        db,
        keep_last=payload.keep_last,
        max_age_days=payload.max_age_days,
        site_id=payload.site_id,
    )
    return {"deleted": deleted, "keep_last": payload.keep_last, "max_age_days": payload.max_age_days}
