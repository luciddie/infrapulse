"""Read-only, bounded operations overview of recorded infrastructure state."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select, func, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import SessionLocal
from app.models.device import Device
from app.models.service import Service
from app.models.incident import Incident
from app.models.service_incident import ServiceIncident
from app.models.port_alert import PortIncident
from app.models.diagnostic_run import DiagnosticRun
from app.services.service_incident_manager import SUCCESS_STATUSES, FAILURE_STATUSES

router = APIRouter(prefix="/api/operations", tags=["Operations"])
RECENT_LIMIT = 20


class DeviceCounts(BaseModel):
    total: int
    online: int
    offline: int
    unknown: int


class ServiceCounts(BaseModel):
    total: int
    enabled: int
    disabled: int
    recorded_healthy: int
    recorded_failed: int
    unknown: int


class IncidentCounts(BaseModel):
    device: int
    service: int
    port: int


class RecentSnapshot(BaseModel):
    run_uid: UUID
    device_uid: UUID
    kind: Literal["passive", "active", "correlation"]
    created_at: datetime
    observed_at: datetime
    schema_version: int


class OperationsOverview(BaseModel):
    observed_at: datetime
    devices: DeviceCounts
    services: ServiceCounts
    open_incidents: IncidentCounts
    recent_snapshots: list[RecentSnapshot]
    recent_snapshots_truncated: bool


def collect_overview() -> OperationsOverview:
    with SessionLocal.begin() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        now = db.scalar(select(func.transaction_timestamp()))
        device_counts = dict(db.execute(select(Device.status, func.count()).group_by(Device.status)).all())
        total = sum(device_counts.values())
        online = device_counts.get("online", 0)
        offline = device_counts.get("offline", 0)
        services = db.execute(select(Service.enabled, Service.status, func.count())
                              .group_by(Service.enabled, Service.status)).all()
        enabled = sum(count for flag, _, count in services if flag)
        disabled = sum(count for flag, _, count in services if not flag)
        healthy = sum(count for flag, status, count in services if flag and status in SUCCESS_STATUSES)
        failed = sum(count for flag, status, count in services if flag and status in FAILURE_STATUSES)

        def open_count(model):
            return db.scalar(select(func.count()).select_from(model).where(model.status == "open"))

        incidents = IncidentCounts(device=open_count(Incident), service=open_count(ServiceIncident),
                                   port=open_count(PortIncident))
        rows = db.execute(select(DiagnosticRun.run_uid, DiagnosticRun.device_uid, DiagnosticRun.kind,
                                 DiagnosticRun.created_at, DiagnosticRun.observed_at, DiagnosticRun.schema_version)
                          .where(DiagnosticRun.created_at <= now)
                          .order_by(DiagnosticRun.created_at.desc(), DiagnosticRun.run_uid.desc())
                          .limit(RECENT_LIMIT + 1)).mappings().all()
        return OperationsOverview(
            observed_at=now,
            devices=DeviceCounts(total=total, online=online, offline=offline, unknown=total-online-offline),
            services=ServiceCounts(total=enabled+disabled, enabled=enabled, disabled=disabled,
                                   recorded_healthy=healthy, recorded_failed=failed, unknown=enabled-healthy-failed),
            open_incidents=incidents,
            recent_snapshots=[RecentSnapshot.model_validate(row) for row in rows[:RECENT_LIMIT]],
            recent_snapshots_truncated=len(rows)>RECENT_LIMIT,
        )


@router.get("/overview", response_model=OperationsOverview)
def overview(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not settings.api_auth_enabled:
        raise HTTPException(403, "Operations overview requires API authentication",
                            headers={"Cache-Control": "no-store"})
    try:
        return collect_overview()
    except SQLAlchemyError:
        raise HTTPException(503, "operations_overview_unavailable",
                            headers={"Cache-Control": "no-store"}) from None
