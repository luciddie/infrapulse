"""Unified Infrastructure Change Stream service: aggregation, link deltas, and flapping detection."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.device_event import DeviceEvent
from app.models.infrastructure_change import InfrastructureChange

EVENT_CATEGORY_MAP: dict[str, tuple[str, str]] = {
    "DEVICE_DISCOVERED": ("device_lifecycle", "info"),
    "DEVICE_ONLINE": ("device_lifecycle", "info"),
    "DEVICE_OFFLINE": ("device_lifecycle", "warning"),
    "HOSTNAME_CHANGED": ("device_lifecycle", "info"),
    "VENDOR_CHANGED": ("device_lifecycle", "info"),
    "IP_CHANGED": ("ip_mac_change", "info"),
    "MAC_DISCOVERED": ("ip_mac_change", "info"),
    "IP_CONFLICT": ("ip_mac_change", "warning"),
    "LINK_APPEARED": ("topology_link", "info"),
    "LINK_DISAPPEARED": ("topology_link", "warning"),
    "FLAPPING_DETECTED": ("flapping", "warning"),
    "CONFIG_DRIFT": ("config_change", "warning"),
    "METADATA_UPDATED": ("config_change", "info"),
    "INCIDENT_OPENED": ("incident", "critical"),
    "INCIDENT_RESOLVED": ("incident", "info"),
    "RCA_ROOT_CAUSE_DETECTED": ("incident", "warning"),
}


def record_infrastructure_change(
    db: Session,
    *,
    device_id: int | None = None,
    site_id: int | None = None,
    category: str,
    event_type: str,
    severity: str = "info",
    source: str,
    summary: str,
    details: dict | None = None,
) -> InfrastructureChange:
    if site_id is None and device_id is not None:
        dev = db.get(Device, device_id)
        if dev is not None:
            site_id = dev.site_id

    row = InfrastructureChange(
        device_id=device_id,
        site_id=site_id,
        category=category,
        event_type=event_type,
        severity=severity,
        source=source,
        summary=summary[:255],
        details=details or {},
    )
    db.add(row)
    try:
        from app.services.notification_engine import evaluate_rules_for_event
        evaluate_rules_for_event(
            db,
            site_id=site_id,
            device_id=device_id,
            event_type=event_type,
            severity=severity,
            title=summary[:200],
            message=f"{event_type} ({source}): {summary}",
            payload=details or {},
        )
    except Exception:
        pass
    return row


def record_topology_link_changes(
    db: Session,
    *,
    device_id: int,
    site_id: int | None = None,
    previous_links: set[tuple[str, str, str]],
    current_links: set[tuple[str, str, str]],
    source: str = "topology_collector",
) -> list[InfrastructureChange]:
    """Compare (local_port, remote_chassis_id, remote_port_id) sets and emit LINK_APPEARED / LINK_DISAPPEARED."""
    created: list[InfrastructureChange] = []
    for local_port, remote_chassis, remote_port in sorted(current_links - previous_links):
        created.append(
            record_infrastructure_change(
                db,
                device_id=device_id,
                site_id=site_id,
                category="topology_link",
                event_type="LINK_APPEARED",
                severity="info",
                source=source,
                summary=f"Link appeared on {local_port} -> {remote_chassis} ({remote_port})",
                details={
                    "local_port": local_port,
                    "remote_chassis_id": remote_chassis,
                    "remote_port_id": remote_port,
                },
            )
        )
    for local_port, remote_chassis, remote_port in sorted(previous_links - current_links):
        created.append(
            record_infrastructure_change(
                db,
                device_id=device_id,
                site_id=site_id,
                category="topology_link",
                event_type="LINK_DISAPPEARED",
                severity="warning",
                source=source,
                summary=f"Link disappeared on {local_port} -> {remote_chassis} ({remote_port})",
                details={
                    "local_port": local_port,
                    "remote_chassis_id": remote_chassis,
                    "remote_port_id": remote_port,
                },
            )
        )
    return created


def check_and_record_flapping(
    db: Session,
    *,
    device_id: int,
    site_id: int | None = None,
    window_minutes: int = 15,
    threshold: int = 4,
    source: str = "flapping_detector",
    now: datetime | None = None,
) -> InfrastructureChange | None:
    """Emit FLAPPING_DETECTED when a device toggles online/offline >= threshold times within window_minutes."""
    ref = now or datetime.now(timezone.utc)
    cutoff = ref - timedelta(minutes=window_minutes)
    transitions = int(
        db.scalar(
            select(func.count(DeviceEvent.id)).where(
                DeviceEvent.device_id == device_id,
                DeviceEvent.event_type.in_(["DEVICE_ONLINE", "DEVICE_OFFLINE"]),
                DeviceEvent.created_at >= cutoff,
            )
        )
        or 0
    )
    if transitions < threshold:
        return None

    already_logged = db.scalar(
        select(InfrastructureChange.id).where(
            InfrastructureChange.device_id == device_id,
            InfrastructureChange.event_type == "FLAPPING_DETECTED",
            InfrastructureChange.created_at >= cutoff,
        ).limit(1)
    )
    if already_logged is not None:
        return None

    return record_infrastructure_change(
        db,
        device_id=device_id,
        site_id=site_id,
        category="flapping",
        event_type="FLAPPING_DETECTED",
        severity="warning",
        source=source,
        summary=f"Flapping detected: {transitions} state transitions in {window_minutes}m",
        details={
            "transitions": transitions,
            "window_minutes": window_minutes,
            "threshold": threshold,
        },
    )
