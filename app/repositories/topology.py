"""Persist normalized observations; callers own the database transaction."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.topology import CollectionRun, NetworkInterface, NeighborObservation

Outcome = Literal["success", "partial", "error"]
ErrorCode = Literal["timeout", "authentication", "transport", "protocol", "limit", "identity_changed", "unsupported"]


def lock_target(db: Session, device_id: int, expected_uid: UUID, expected_ip: str) -> Device:
    """Revalidate the target after external collection, before writing."""
    device = db.scalar(
        select(Device).where(Device.id == device_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if device is None or device.device_uid != expected_uid or device.ip_address != expected_ip:
        raise ValueError("Collection target changed")
    return device


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Observation timestamp must be timezone-aware")


def upsert_interface(
    db: Session, *, device_id: int, collector: str, interface_key: str,
    name: str, observed_at: datetime, admin_status: str, oper_status: str,
    description: str | None = None, mac_address: str | None = None,
    speed_bps: int | None = None,
) -> NetworkInterface:
    _aware(observed_at)
    stmt = insert(NetworkInterface).values(
        device_id=device_id, collector=collector, interface_key=interface_key,
        name=name, description=description, mac_address=mac_address,
        admin_status=admin_status, oper_status=oper_status, speed_bps=speed_bps,
        first_seen=observed_at, last_seen=observed_at,
    )
    excluded = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        constraint="uq_network_interface_identity",
        set_={
            "name": excluded.name, "description": excluded.description,
            "mac_address": excluded.mac_address, "admin_status": excluded.admin_status,
            "oper_status": excluded.oper_status, "speed_bps": excluded.speed_bps,
            "last_seen": excluded.last_seen,
            "first_seen": func.least(NetworkInterface.first_seen, excluded.first_seen),
        },
        where=NetworkInterface.last_seen < excluded.last_seen,
    ).returning(NetworkInterface)
    row = db.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()
    if row is not None:
        return row
    return db.scalars(
        select(NetworkInterface).where(
            NetworkInterface.device_id == device_id,
            NetworkInterface.collector == collector,
            NetworkInterface.interface_key == interface_key,
        ).execution_options(populate_existing=True)
    ).one()


def upsert_neighbor(
    db: Session, *, local_interface_id: int, protocol: str,
    remote_chassis_id: str, remote_port_id: str, observed_at: datetime,
    expires_at: datetime, remote_system_name: str | None = None,
    remote_management_address: str | None = None,
    remote_device_id: int | None = None,
) -> NeighborObservation:
    _aware(observed_at)
    _aware(expires_at)
    if expires_at < observed_at:
        raise ValueError("Neighbor expiration precedes observation")
    existed = db.scalar(
        select(NeighborObservation.id).where(
            NeighborObservation.local_interface_id == local_interface_id,
            NeighborObservation.protocol == protocol,
            NeighborObservation.remote_chassis_id == remote_chassis_id,
            NeighborObservation.remote_port_id == remote_port_id,
        ).limit(1)
    )
    stmt = insert(NeighborObservation).values(
        local_interface_id=local_interface_id, protocol=protocol,
        remote_chassis_id=remote_chassis_id, remote_port_id=remote_port_id,
        remote_system_name=remote_system_name,
        remote_management_address=remote_management_address,
        remote_device_id=remote_device_id,
        first_seen=observed_at, last_seen=observed_at, expires_at=expires_at,
    )
    excluded = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        constraint="uq_neighbor_evidence",
        set_={
            "remote_system_name": excluded.remote_system_name,
            "remote_management_address": excluded.remote_management_address,
            "remote_device_id": excluded.remote_device_id,
            "last_seen": excluded.last_seen, "expires_at": excluded.expires_at,
            "first_seen": func.least(NeighborObservation.first_seen, excluded.first_seen),
        },
        where=NeighborObservation.last_seen < excluded.last_seen,
    ).returning(NeighborObservation)
    row = db.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()
    if row is None:
        row = db.scalars(
            select(NeighborObservation).where(
                NeighborObservation.local_interface_id == local_interface_id,
                NeighborObservation.protocol == protocol,
                NeighborObservation.remote_chassis_id == remote_chassis_id,
                NeighborObservation.remote_port_id == remote_port_id,
            ).execution_options(populate_existing=True)
        ).one()
    if existed is None:
        from app.services.change_stream import record_infrastructure_change
        iface = db.get(NetworkInterface, local_interface_id)
        dev_id = iface.device_id if iface is not None else None
        port_label = iface.name if iface is not None else f"iface #{local_interface_id}"
        target_label = remote_system_name or remote_management_address or remote_chassis_id
        record_infrastructure_change(
            db,
            device_id=dev_id,
            category="topology_link",
            event_type="LINK_APPEARED",
            severity="info",
            source=protocol,
            summary=f"Link appeared on {port_label} -> {target_label} ({remote_port_id})",
            details={
                "local_port": port_label,
                "remote_chassis_id": remote_chassis_id,
                "remote_port_id": remote_port_id,
                "remote_system_name": remote_system_name,
            },
        )
    return row


def record_collection(
    db: Session, *, device_id: int, collector: str, started_at: datetime,
    finished_at: datetime, outcome: Outcome, error_code: ErrorCode | None = None,
) -> CollectionRun:
    _aware(started_at)
    _aware(finished_at)
    if finished_at < started_at or outcome not in ("success", "partial", "error"):
        raise ValueError("Invalid collection outcome or timestamps")
    if error_code not in (None, "timeout", "authentication", "transport", "protocol",
                          "limit", "identity_changed", "unsupported"):
        raise ValueError("Invalid collection error classification")
    if outcome == "success" and error_code is not None:
        raise ValueError("Successful collection cannot have an error code")
    run = CollectionRun(
        device_id=device_id, collector=collector, started_at=started_at,
        finished_at=finished_at, outcome=outcome, error_code=error_code,
    )
    db.add(run)
    db.flush()
    return run
