from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.incident import Incident, IncidentHistory


def record_incident_event(
    db: Session,
    *,
    incident_id: int,
    action: str,
    actor: str | None = None,
    details: str | None = None,
) -> IncidentHistory:
    entry = IncidentHistory(
        incident_id=incident_id,
        action=action,
        actor=actor,
        details=details,
    )
    db.add(entry)
    db.flush()
    return entry


def get_open_incident(
    db: Session,
    device_id: int,
) -> Incident | None:
    stmt = select(Incident).where(
        Incident.device_id == device_id,
        Incident.status == "open",
    )
    return db.scalar(stmt)


def create_incident(
    db: Session,
    device_id: int,
    reason: str,
    *,
    severity: str = "warning",
    suppressed_by_maintenance: bool = False,
    correlation_group: str | None = None,
    actor: str = "system",
) -> Incident:
    incident = Incident(
        device_id=device_id,
        status="open",
        severity=severity,
        reason=reason,
        suppressed_by_maintenance=suppressed_by_maintenance,
        correlation_group=correlation_group,
    )
    db.add(incident)
    db.flush()
    record_incident_event(
        db,
        incident_id=incident.id,
        action="created",
        actor=actor,
        details=reason,
    )
    return incident


def resolve_incident(
    db: Session,
    incident: Incident,
    *,
    actor: str = "system",
    note: str | None = None,
) -> None:
    incident.status = "resolved"
    incident.resolved_at = datetime.now(timezone.utc)
    if note is not None and note.strip():
        incident.operator_notes = note.strip()
    record_incident_event(
        db,
        incident_id=incident.id,
        action="resolved",
        actor=actor,
        details=note.strip() if note and note.strip() else "Incident resolved",
    )


def acknowledge_incident(
    db: Session,
    incident: Incident,
    *,
    actor: str | None = None,
    note: str | None = None,
) -> None:
    incident.acknowledged_at = datetime.now(timezone.utc)
    if actor:
        incident.acknowledged_by = actor[:120]
    if note is not None and note.strip():
        incident.operator_notes = note.strip()
    record_incident_event(
        db,
        incident_id=incident.id,
        action="acknowledged",
        actor=actor,
        details=note.strip() if note and note.strip() else "Acknowledged by operator",
    )


def list_incidents(
    db: Session,
    status: str | None = None,
    severity: str | None = None,
    acknowledged: bool | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Incident]:
    stmt = select(Incident)

    if status is not None:
        stmt = stmt.where(Incident.status == status)
    if severity is not None:
        stmt = stmt.where(Incident.severity == severity)
    if acknowledged is True:
        stmt = stmt.where(Incident.acknowledged_at.is_not(None))
    elif acknowledged is False:
        stmt = stmt.where(Incident.acknowledged_at.is_(None))
    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.join(Device, Device.id == Incident.device_id).where(
            Incident.reason.ilike(pattern)
            | Device.ip_address.ilike(pattern)
            | Device.hostname.ilike(pattern)
        )

    stmt = (
        stmt.order_by(Incident.started_at.desc(), Incident.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(stmt).all())
