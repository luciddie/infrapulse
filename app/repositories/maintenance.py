"""Transactional maintenance repository. Callers own the transaction."""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select, func, text

from app.models.asset import DeviceGroup, DeviceGroupMember
from app.models.device import Device
from app.models.maintenance import MaintenanceWindow, MaintenanceTarget
from app.services.maintenance_windows import (
    MaintenanceRequest, MAX_TARGETS, MAX_PENDING, MAX_WINDOWS,
    utc, validated_interval,
)


class MaintenanceError(ValueError):
    """Fixed, safe operator-facing error classification."""


def _serialize(db):
    # Separate namespace from collection leadership. Transaction-scoped lock.
    db.execute(text("SET LOCAL lock_timeout = 1000"))
    db.execute(text("SELECT pg_advisory_xact_lock(1229997650, 171)"))


def create_window(db, request: MaintenanceRequest, *, now=None):
    _serialize(db)
    # Evaluate time after lock acquisition, not before waiting for another creator.
    now = utc(now if now is not None else datetime.now(timezone.utc))
    try:
        start, end = validated_interval(request, now)
    except ValueError:
        raise MaintenanceError("invalid_interval") from None
    total = db.scalar(select(func.count()).select_from(MaintenanceWindow)) or 0
    pending = db.scalar(select(func.count()).select_from(MaintenanceWindow).where(
        MaintenanceWindow.cancelled_at.is_(None), MaintenanceWindow.ends_at > now)) or 0
    if total >= MAX_WINDOWS or pending >= MAX_PENDING:
        raise MaintenanceError("capacity")
    group_name = None
    if request.target_type == "device":
        uid = db.scalar(select(Device.device_uid).where(Device.device_uid == request.device_uid))
        if uid is None:
            raise MaintenanceError("target_not_found")
        targets = [uid]
    else:
        # A single SQL statement snapshots group identity/name and members.
        # Outer joins distinguish missing groups from empty groups.
        rows = db.execute(select(DeviceGroup.name, Device.device_uid)
            .outerjoin(DeviceGroupMember, DeviceGroupMember.group_id == DeviceGroup.id)
            .outerjoin(Device, Device.id == DeviceGroupMember.device_id)
            .where(DeviceGroup.id == request.group_id)
            .order_by(Device.device_uid).limit(MAX_TARGETS + 1)).all()
        if not rows:
            raise MaintenanceError("target_not_found")
        group_name = rows[0][0]
        targets = [uid for _, uid in rows if uid is not None]
        if not targets:
            raise MaintenanceError("empty_group")
        if len(targets) > MAX_TARGETS:
            raise MaintenanceError("target_limit")
    row = MaintenanceWindow(window_uid=uuid4(), created_at=now, starts_at=start,
        ends_at=end, reason=request.reason, target_type=request.target_type,
        source_group_id=request.group_id, source_group_name=group_name)
    db.add(row)
    db.flush()
    db.add_all([MaintenanceTarget(window_uid=row.window_uid, device_uid=uid) for uid in targets])
    db.flush()
    return row


def cancel_window(db, window_uid, *, now=None):
    _serialize(db)
    now = utc(now if now is not None else datetime.now(timezone.utc))
    row = db.scalar(select(MaintenanceWindow).where(
        MaintenanceWindow.window_uid == window_uid).with_for_update()
        .execution_options(populate_existing=True))
    if row is None:
        raise MaintenanceError("window_not_found")
    if row.cancelled_at is not None:
        return row
    if now >= row.ends_at:
        raise MaintenanceError("already_ended")
    if now < row.created_at:
        raise MaintenanceError("invalid_interval")
    row.cancelled_at = now
    db.flush()
    return row
