"""Reports Center API: preview, CSV/PDF export, and periodic report schedules."""

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.models.report_schedule import ReportRun, ReportSchedule
from app.security import ensure_site_access, get_allowed_site_ids
from app.services.reports import (
    build_report,
    compute_next_run,
    generate_scheduled_report,
    render_report_csv,
    render_report_pdf,
)

router = APIRouter(prefix="/api/reports", tags=["Reports"])

ReportType = Literal["inventory", "availability", "incidents", "sla", "changes"]


class ReportScheduleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    report_type: ReportType
    export_format: Literal["csv", "pdf"] = "csv"
    cadence: Literal["daily", "weekly", "monthly"] = "weekly"
    window: Literal["24h", "7d", "30d", "90d"] = "7d"
    sla_target_pct: float = Field(default=99.9, ge=50.0, le=100.0)
    group_id: int | None = Field(default=None, ge=1)
    site_id: int | None = Field(default=None, ge=1)
    recipient_channel: Literal["archive", "telegram"] = "archive"
    enabled: bool = True


class ReportSchedulePatch(BaseModel):
    enabled: bool | None = None
    cadence: Literal["daily", "weekly", "monthly"] | None = None
    export_format: Literal["csv", "pdf"] | None = None


def _serialize_schedule(row: ReportSchedule) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "report_type": row.report_type,
        "export_format": row.export_format,
        "cadence": row.cadence,
        "window": row.window,
        "sla_target_pct": row.sla_target_pct,
        "group_id": row.group_id,
        "site_id": row.site_id,
        "recipient_channel": row.recipient_channel,
        "enabled": row.enabled,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
        "last_row_count": row.last_row_count,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get("/preview")
def preview_report(
    request: Request,
    report_type: ReportType = Query(default="inventory"),
    window: Literal["24h", "7d", "30d", "90d", "custom"] = Query(default="7d"),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    sla_target: float = Query(default=99.9, ge=50.0, le=100.0),
    group_id: int | None = Query(default=None, ge=1),
    site_id: int | None = Query(default=None, ge=1),
    status: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    try:
        report = build_report(
            db,
            report_type=report_type,
            window=window,
            start_at=start_at,
            end_at=end_at,
            sla_target_pct=sla_target,
            group_id=group_id,
            status_filter=status,
            q=q,
            limit=limit,
        )
        if site_id is not None or allowed is not None:
            dev_stmt = select(Device.id)
            if site_id is not None:
                dev_stmt = dev_stmt.where(Device.site_id == site_id)
            if allowed is not None:
                dev_stmt = dev_stmt.where(Device.site_id.in_(allowed))
            allowed_dev_ids = set(db.scalars(dev_stmt).all())
            if isinstance(report.get("rows"), list):
                report["rows"] = [r for r in report["rows"] if r.get("device_id", r.get("id")) in allowed_dev_ids]
                report["row_count"] = len(report["rows"])
        return report
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/export")
def export_report(
    request: Request,
    report_type: ReportType = Query(default="inventory"),
    format: Literal["csv", "pdf"] = Query(default="csv"),
    window: Literal["24h", "7d", "30d", "90d", "custom"] = Query(default="7d"),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    sla_target: float = Query(default=99.9, ge=50.0, le=100.0),
    group_id: int | None = Query(default=None, ge=1),
    site_id: int | None = Query(default=None, ge=1),
    status: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=500, ge=1, le=5000),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    try:
        report = build_report(
            db,
            report_type=report_type,
            window=window,
            start_at=start_at,
            end_at=end_at,
            sla_target_pct=sla_target,
            group_id=group_id,
            status_filter=status,
            q=q,
            limit=limit,
        )
        if site_id is not None or allowed is not None:
            dev_stmt = select(Device.id)
            if site_id is not None:
                dev_stmt = dev_stmt.where(Device.site_id == site_id)
            if allowed is not None:
                dev_stmt = dev_stmt.where(Device.site_id.in_(allowed))
            allowed_dev_ids = set(db.scalars(dev_stmt).all())
            if isinstance(report.get("rows"), list):
                report["rows"] = [r for r in report["rows"] if r.get("device_id", r.get("id")) in allowed_dev_ids]
                report["row_count"] = len(report["rows"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if format == "pdf":
        content = render_report_pdf(report)
        return Response(
            content=content,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="infrapulse-{report_type}-report.pdf"'
            },
        )
    content = render_report_csv(report)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="infrapulse-{report_type}-report.csv"'
        },
    )


@router.get("/schedules")
def list_report_schedules(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(ReportSchedule).order_by(ReportSchedule.id.asc())
    if site_id is not None:
        stmt = stmt.where(ReportSchedule.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(ReportSchedule.site_id.in_(allowed))
    rows = list(db.scalars(stmt))
    return {"total": len(rows), "schedules": [_serialize_schedule(r) for r in rows]}


@router.post("/schedules", status_code=201)
def create_report_schedule(payload: ReportScheduleCreate, request: Request, db: Session = Depends(get_db)):
    if payload.site_id is not None:
        ensure_site_access(request, db, payload.site_id)
    now = datetime.now(timezone.utc)
    row = ReportSchedule(
        name=payload.name.strip(),
        report_type=payload.report_type,
        export_format=payload.export_format,
        cadence=payload.cadence,
        window=payload.window,
        sla_target_pct=payload.sla_target_pct,
        group_id=payload.group_id,
        site_id=payload.site_id,
        recipient_channel=payload.recipient_channel,
        enabled=payload.enabled,
        next_run_at=compute_next_run(payload.cadence, now) if payload.enabled else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"schedule": _serialize_schedule(row)}


@router.patch("/schedules/{schedule_id}")
def update_report_schedule(
    schedule_id: int,
    payload: ReportSchedulePatch,
    db: Session = Depends(get_db),
):
    row = db.get(ReportSchedule, schedule_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Report schedule not found")
    if payload.enabled is not None:
        row.enabled = payload.enabled
    if payload.cadence is not None:
        row.cadence = payload.cadence
    if payload.export_format is not None:
        row.export_format = payload.export_format
    row.next_run_at = compute_next_run(row.cadence) if row.enabled else None
    db.commit()
    db.refresh(row)
    return {"schedule": _serialize_schedule(row)}


@router.get("/runs")
def list_report_runs(limit: int = Query(default=30, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.execute(
        select(ReportRun, ReportRun.artifact.is_not(None)).order_by(
            ReportRun.generated_at.desc(), ReportRun.id.desc()
        ).limit(limit)
    ).all()
    return {
        "total": len(rows),
        "runs": [
            {
                "id": r.id,
                "schedule_id": r.schedule_id,
                "report_type": r.report_type,
                "export_format": r.export_format,
                "status": r.status,
                "row_count": r.row_count,
                "error": r.error,
                "generated_at": r.generated_at.isoformat() if r.generated_at else None,
                "download_available": has_artifact,
            }
            for r, has_artifact in rows
        ],
    }


@router.get("/runs/{run_id}/download")
def download_report_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(ReportRun, run_id)
    if run is None or run.artifact is None or run.status != "completed":
        raise HTTPException(status_code=404, detail="Report artifact not available")
    media_type = "application/pdf" if run.export_format == "pdf" else "text/csv; charset=utf-8"
    return Response(
        content=run.artifact,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="infrapulse-report-{run.id}.{run.export_format}"'},
    )


@router.post("/schedules/{schedule_id}/run")
def run_report_schedule_now(schedule_id: int, db: Session = Depends(get_db)):
    row = db.get(ReportSchedule, schedule_id, with_for_update=True)
    if row is None:
        raise HTTPException(status_code=404, detail="Report schedule not found")
    now = datetime.now(timezone.utc)
    run = generate_scheduled_report(db, row, now)
    db.commit()
    db.refresh(row)
    return {"schedule": _serialize_schedule(row), "generated_rows": row.last_row_count, "run_id": run.id}


@router.delete("/schedules/{schedule_id}")
def delete_report_schedule(schedule_id: int, db: Session = Depends(get_db)):
    row = db.get(ReportSchedule, schedule_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Report schedule not found")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": schedule_id}
