import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.repositories.incidents import (
    create_incident,
    get_open_incident,
    resolve_incident,
)
from app.services.monitoring_scheduler import _active_maintenance_device_uids
from app.services.notifications_center import notification_center


logger = logging.getLogger("infrapulse.incidents")

CRITICAL_CATEGORIES = {"Router", "Managed Switch", "Server", "IP PBX"}


def _infer_severity(device: Device | None) -> str:
    if device is not None and device.category in CRITICAL_CATEGORIES:
        return "critical"
    return "warning"


def process_health_check(
    db: Session,
    device_id: int,
    status: str,
) -> str | None:
    threshold = settings.incident_failure_threshold

    if not 1 <= threshold <= 100:
        raise ValueError("Invalid incident threshold")

    incident = get_open_incident(db, device_id)
    device = db.get(Device, device_id)
    now = datetime.now(timezone.utc)
    in_maint = bool(
        device is not None
        and device.device_uid is not None
        and device.device_uid in _active_maintenance_device_uids(db, now)
    )
    target_label = (
        f"{device.hostname} ({device.ip_address})"
        if device is not None and device.hostname
        else (device.ip_address if device is not None else f"device #{device_id}")
    )

    if status == "online":
        if incident is not None:
            resolve_incident(db, incident, actor="system", note="Device returned online")
            notification_center.dispatch(
                event_type="device_recovered",
                channel="telegram" if settings.telegram_enabled else "internal",
                title=f"Recovered: {target_label}",
                message=f"Device {target_label} returned online.",
                dedup_key=f"incident-recover:{device_id}",
                cooldown_seconds=300,
                maintenance_active=in_maint,
            )
            return "resolved"
        return None

    if status != "no_response":
        return None

    if incident is not None:
        return None

    stmt = (
        select(HealthCheck.status)
        .where(HealthCheck.device_id == device_id)
        .order_by(
            HealthCheck.checked_at.desc(),
            HealthCheck.id.desc(),
        )
        .limit(threshold)
    )

    statuses = list(db.scalars(stmt).all())

    if (
        len(statuses) == threshold
        and all(s == "no_response" for s in statuses)
    ):
        reason = f"{threshold} consecutive ICMP failures"
        severity = _infer_severity(device)
        create_incident(
            db,
            device_id,
            reason=reason,
            severity=severity,
            suppressed_by_maintenance=in_maint,
            actor="system",
        )
        notification_center.dispatch(
            event_type="device_offline",
            channel="telegram" if settings.telegram_enabled else "internal",
            title=f"[{severity.upper()}] Offline: {target_label}",
            message=f"Device {target_label}: {reason}.",
            dedup_key=f"incident-open:{device_id}",
            cooldown_seconds=300,
            maintenance_active=in_maint,
        )
        return "opened"

    return None
