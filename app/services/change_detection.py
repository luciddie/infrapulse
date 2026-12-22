"""Transactional device change events. Callers own the transaction."""
from typing import Literal

from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.device_event import DeviceEvent

EventType = Literal[
    "DEVICE_DISCOVERED", "DEVICE_ONLINE", "DEVICE_OFFLINE",
    "IP_CHANGED", "MAC_DISCOVERED", "HOSTNAME_CHANGED",
    "VENDOR_CHANGED", "IP_CONFLICT",
]


def record_event(db: Session, device_id: int, event_type: EventType,
                 source: str, details: dict) -> None:
    from app.services.change_stream import (
        EVENT_CATEGORY_MAP,
        check_and_record_flapping,
        record_infrastructure_change,
    )

    db.add(DeviceEvent(device_id=device_id, event_type=event_type,
                       source=source, details=details))
    db.flush()
    category, severity = EVENT_CATEGORY_MAP.get(event_type, ("device_lifecycle", "info"))
    dev = db.get(Device, device_id)
    summary_target = dev.ip_address if dev is not None else f"device #{device_id}"
    record_infrastructure_change(
        db,
        device_id=device_id,
        site_id=dev.site_id if dev is not None else None,
        category=category,
        event_type=event_type,
        severity=severity,
        source=source,
        summary=f"{event_type} on {summary_target}",
        details=details,
    )
    if event_type in ("DEVICE_ONLINE", "DEVICE_OFFLINE"):
        check_and_record_flapping(
            db,
            device_id=device_id,
            site_id=dev.site_id if dev is not None else None,
            source=source,
        )


def snapshot(device: Device) -> dict:
    return {field: getattr(device, field) for field in
            ("ip_address", "mac_address", "hostname", "vendor", "status")}


def record_changes(db: Session, device: Device, before: dict, source: str) -> None:
    after = snapshot(device)
    for field, event in (("ip_address", "IP_CHANGED"),
                         ("hostname", "HOSTNAME_CHANGED"),
                         ("vendor", "VENDOR_CHANGED")):
        if before[field] != after[field]:
            record_event(db, device.id, event, source,
                         {"before": before[field], "after": after[field]})
    if not before["mac_address"] and after["mac_address"]:
        record_event(db, device.id, "MAC_DISCOVERED", source,
                     {"before": before["mac_address"], "after": after["mac_address"]})
    if before["status"] != after["status"] and after["status"] in ("online", "offline"):
        event = "DEVICE_ONLINE" if after["status"] == "online" else "DEVICE_OFFLINE"
        record_event(db, device.id, event, source,
                     {"before": before["status"], "after": after["status"]})
