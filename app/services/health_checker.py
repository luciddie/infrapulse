import logging

from time import perf_counter
from datetime import datetime, timezone

from sqlalchemy import select

from app.database import SessionLocal
from app.config import settings
from app.services.maintenance_policy import notification_allowed
from app.security import enforce_network_policy
from app.models.device import Device
from app.services.change_detection import record_changes, snapshot

from app.metrics import (
    record_check,
    record_incident
)

from app.services.icmp import ping_host
from app.services.incident_manager import process_health_check
from app.services.alert_manager import notify_incident
from app.repositories.health_checks import create_health_check


logger = logging.getLogger("infrapulse.health")


def check_device(device_id: int) -> dict:

    started = perf_counter()

    with SessionLocal() as db:
        device = db.get(Device, device_id)

        if device is None:
            raise ValueError("Device not found")

        ip_address = device.ip_address
        device_uid = device.device_uid

    enforce_network_policy(ip_address)

    try:
        result = ping_host(ip_address)

    except Exception as exc:
        result = {
            "ip": ip_address,
            "status": "unknown",
            "latency_ms": None,
            "latency_upper_bound_ms": None,
            "error": str(exc)
        }

    with SessionLocal.begin() as db:

        device = db.scalar(
            select(Device)
            .where(Device.id == device_id)
            .with_for_update()
        )

        if device is None:
            raise ValueError("Device not found")

        if device.ip_address != ip_address or device.device_uid != device_uid:
            raise ValueError("Device IP changed during health check; retry")

        check = create_health_check(
            db,
            device_id,
            result
        )

        before = snapshot(device)
        device.status = result["status"]
        record_changes(db, device, before, "monitoring")

        incident_event = process_health_check(
            db,
            device_id,
            result["status"]
        )

        if result["status"] == "online":
            device.last_seen = datetime.now(
                timezone.utc
            )

        event_at = check.checked_at
        response = {
            "check_id": check.id,
            "device_id": device_id,
            "ip_address": ip_address,
            "status": check.status,
            "latency_ms": check.latency_ms,
            "latency_upper_bound_ms":
                check.latency_upper_bound_ms,
            "checked_at": check.checked_at.isoformat(),
            "error": check.error,
            "incident_event": incident_event
        }

    record_check(
        protocol="icmp",
        status=response["status"],
        duration=perf_counter() - started
    )

    if incident_event is not None:

        record_incident(
            incident_type="device",
            event=incident_event
        )

        try:
            if (not settings.maintenance_enabled or notification_allowed(
                device_uid=device_uid, event_kind="device",
                event_ref=str(response["check_id"]), event_at=event_at
            )):
                notify_incident(incident_event, device_id, ip_address)

        except Exception as exc:
            logger.warning(
                "Notification failed: %s",
                type(exc).__name__
            )

    return response
