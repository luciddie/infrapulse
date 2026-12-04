"""Read-only operator views; never expose notification payloads or leases."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.port_alert import PortAlertRuleRecord, PortIncident, PortNotification

router = APIRouter(prefix="/api", tags=["Port Incidents"])
Kind = Literal["link_down", "flapping", "utilization", "errors", "discards"]


def rule_view(row):
    return {name: getattr(row, name) for name in (
        "device_uid", "collector", "interface_key", "expected_name", "expected_mac",
        "kind", "enabled", "max_gap_seconds", "consecutive", "flap_window_seconds",
        "flap_threshold", "open_threshold", "recovery_threshold", "allow_estimated",
        "cursor_at", "last_outcome"
    )} | {"id": str(row.id)}


def incident_view(incident, rule, notifications):
    return {
        "id": str(incident.id), "rule_id": str(rule.id),
        "device_uid": rule.device_uid, "collector": rule.collector,
        "interface_key": rule.interface_key, "interface_name": rule.expected_name,
        "kind": rule.kind, "rule_enabled": rule.enabled,
        "status": incident.status, "reason": incident.reason,
        "started_at": incident.started_at, "resolved_at": incident.resolved_at,
        "opened_value": incident.opened_value, "resolved_value": incident.resolved_value,
        "recovery_reason": incident.recovery_reason,
        "notifications": notifications,
    }


def notification_views(db, ids):
    result = {}
    if ids:
        for row in db.execute(select(PortNotification.incident_id, PortNotification.event,
                                     PortNotification.status, PortNotification.attempts,
                                     PortNotification.sent_at)
                              .where(PortNotification.incident_id.in_(ids))):
            result.setdefault(row.incident_id, {})[row.event] = {
                "status": row.status, "attempts": row.attempts, "sent_at": row.sent_at}
    return result


@router.get("/port-alert-rules")
def rules(device_uid: UUID | None = None, enabled: bool | None = None,
          limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=1000000),
          db: Session = Depends(get_db)):
    stmt = select(PortAlertRuleRecord)
    if device_uid is not None:
        stmt = stmt.where(PortAlertRuleRecord.device_uid == device_uid)
    if enabled is not None:
        stmt = stmt.where(PortAlertRuleRecord.enabled == enabled)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(PortAlertRuleRecord.id).offset(offset).limit(limit))
    return {"total": total, "limit": limit, "offset": offset, "rules": [rule_view(r) for r in rows]}


@router.get("/port-incidents")
def incidents(status: Literal["open", "resolved"] | None = None,
              kind: Kind | None = None, device_uid: UUID | None = None,
              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=1000000),
              db: Session = Depends(get_db)):
    stmt = select(PortIncident, PortAlertRuleRecord).join(
        PortAlertRuleRecord, PortIncident.rule_id == PortAlertRuleRecord.id)
    if status is not None:
        stmt = stmt.where(PortIncident.status == status)
    if kind is not None:
        stmt = stmt.where(PortAlertRuleRecord.kind == kind)
    if device_uid is not None:
        stmt = stmt.where(PortAlertRuleRecord.device_uid == device_uid)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(PortIncident.started_at.desc(), PortIncident.id.desc())
                      .offset(offset).limit(limit)).all()
    delivery = notification_views(db, [incident.id for incident, _ in rows])
    return {"total": total, "limit": limit, "offset": offset,
            "incidents": [incident_view(i, r, delivery.get(i.id, {})) for i, r in rows]}


@router.get("/port-incidents/summary")
def summary(db: Session = Depends(get_db)):
    counts = dict(db.execute(select(PortIncident.status, func.count())
                             .group_by(PortIncident.status)).all())
    opened, resolved = counts.get("open", 0), counts.get("resolved", 0)
    return {"open_incidents": opened, "resolved_incidents": resolved,
            "total_incidents": opened + resolved}


@router.get("/port-incidents/{incident_id}")
def detail(incident_id: int, db: Session = Depends(get_db)):
    if not 1 <= incident_id <= 9223372036854775807:
        raise HTTPException(404, "Port incident not found")
    row = db.execute(select(PortIncident, PortAlertRuleRecord).join(
        PortAlertRuleRecord, PortIncident.rule_id == PortAlertRuleRecord.id)
        .where(PortIncident.id == incident_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Port incident not found")
    incident, rule = row
    return incident_view(incident, rule, notification_views(db, [incident.id]).get(incident.id, {}))
