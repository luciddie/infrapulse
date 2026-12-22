from datetime import datetime, timezone
import re

from sqlalchemy import select, func, or_, cast, update
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Session

from app.models.asset import DeviceGroupMember, DeviceTag
from app.models.device import Device
from app.models.device_ip_history import DeviceIpHistory
from app.models.ip_conflict import IpConflict
from app.services.change_detection import record_event, record_changes, snapshot

_MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


def normalize_mac(mac: str | None) -> str | None:
    if not mac:
        return None
    cleaned = mac.strip().lower().replace("-", ":")
    return cleaned if _MAC_RE.match(cleaned) else None


def is_globally_unique_candidate_mac(mac: str | None) -> bool:
    """Return True only for unicast, globally-administered (non-LAA) MAC addresses."""
    norm = normalize_mac(mac)
    if not norm or norm in {"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"}:
        return False
    first_octet = int(norm.split(":", 1)[0], 16)
    is_multicast = bool(first_octet & 0x01)
    is_locally_administered = bool(first_octet & 0x02)
    return not is_multicast and not is_locally_administered


def get_device_by_ip(
    db: Session,
    ip_address: str,
    *,
    site_id: int | None = None,
) -> Device | None:
    site_cond = Device.site_id == site_id if site_id is not None else Device.site_id.is_(None)
    return db.scalar(
        select(Device).where(
            Device.ip_address == ip_address,
            site_cond,
        )
    )


def _record_ip_history(
    db: Session,
    device_id: int,
    ip_address: str,
    mac_address: str | None,
    now: datetime,
) -> None:
    current = db.scalar(
        select(DeviceIpHistory).where(
            DeviceIpHistory.device_id == device_id,
            DeviceIpHistory.is_current.is_(True),
        )
    )
    if current is not None and current.ip_address == ip_address:
        current.last_seen = now
        if mac_address and not current.mac_address:
            current.mac_address = mac_address
        return

    if current is not None:
        db.execute(
            update(DeviceIpHistory)
            .where(
                DeviceIpHistory.device_id == device_id,
                DeviceIpHistory.is_current.is_(True),
            )
            .values(is_current=False)
        )

    db.add(
        DeviceIpHistory(
            device_id=device_id,
            ip_address=ip_address,
            mac_address=mac_address,
            is_current=True,
            first_seen=now,
            last_seen=now,
        )
    )


def _record_ip_conflict(
    db: Session,
    ip_address: str,
    observed_macs: list[str],
    device_ids: list[int],
    now: datetime,
) -> None:
    conflict = db.scalar(
        select(IpConflict).where(
            IpConflict.ip_address == ip_address,
            IpConflict.status == "open",
        )
    )
    macs_sorted = sorted({m for m in observed_macs if m})
    ids_sorted = sorted({int(i) for i in device_ids if i is not None})
    if conflict is not None:
        conflict.observed_macs = sorted(set(conflict.observed_macs or []) | set(macs_sorted))
        conflict.device_ids = sorted(set(conflict.device_ids or []) | set(ids_sorted))
        conflict.last_seen_at = now
        return

    for device_id in ids_sorted:
        record_event(db, device_id, "IP_CONFLICT", "discovery",
                     {"ip_address": ip_address, "observed_macs": macs_sorted, "device_ids": ids_sorted})

    db.add(
        IpConflict(
            ip_address=ip_address,
            observed_macs=macs_sorted,
            device_ids=ids_sorted,
            status="open",
            detected_at=now,
            last_seen_at=now,
        )
    )


def upsert_device(
    db: Session,
    data: dict
) -> Device:
    now = datetime.now(timezone.utc)
    ip_addr = data["ip"]
    raw_mac = data.get("mac")
    norm_mac = normalize_mac(raw_mac) or raw_mac
    hostname = data.get("hostname")
    vendor = data.get("vendor")
    site_id = data.get("site_id")
    site_cond = Device.site_id == site_id if site_id is not None else Device.site_id.is_(None)

    existing_by_ip = db.scalar(
        select(Device).where(Device.ip_address == ip_addr, site_cond).with_for_update()
    )
    if existing_by_ip is not None:
        before = snapshot(existing_by_ip)
        prev_mac = normalize_mac(existing_by_ip.mac_address) or existing_by_ip.mac_address
        if (
            prev_mac
            and norm_mac
            and prev_mac != norm_mac
            and is_globally_unique_candidate_mac(prev_mac)
            and is_globally_unique_candidate_mac(norm_mac)
        ):
            _record_ip_conflict(
                db,
                ip_addr,
                [prev_mac, norm_mac],
                [existing_by_ip.id],
                now,
            )
        elif not existing_by_ip.mac_address and raw_mac:
            existing_by_ip.mac_address = raw_mac

        if hostname is not None:
            existing_by_ip.hostname = hostname
        if vendor is not None:
            existing_by_ip.vendor = vendor
        existing_by_ip.status = "online"
        existing_by_ip.last_seen = now
        existing_by_ip.updated_at = now
        db.flush()
        _record_ip_history(db, existing_by_ip.id, ip_addr, existing_by_ip.mac_address, now)
        record_changes(db, existing_by_ip, before, "discovery")
        return existing_by_ip

    if norm_mac and is_globally_unique_candidate_mac(norm_mac):
        mac_matches = list(
            db.scalars(
                select(Device)
                .where(func.lower(Device.mac_address) == norm_mac, site_cond)
                .with_for_update()
            ).all()
        )
        if len(mac_matches) == 1:
            device = mac_matches[0]
            before = snapshot(device)
            device.ip_address = ip_addr
            if hostname is not None:
                device.hostname = hostname
            if vendor is not None:
                device.vendor = vendor
            device.status = "online"
            device.last_seen = now
            device.updated_at = now
            db.flush()
            _record_ip_history(db, device.id, ip_addr, norm_mac, now)
            record_changes(db, device, before, "discovery")
            return device
        if len(mac_matches) > 1:
            _record_ip_conflict(
                db,
                ip_addr,
                [norm_mac],
                [d.id for d in mac_matches],
                now,
            )

    device = Device(
        ip_address=ip_addr,
        site_id=site_id,
        site=data.get("site"),
        mac_address=raw_mac,
        hostname=hostname,
        vendor=vendor,
        status="online",
        first_seen=now,
        last_seen=now,
    )
    db.add(device)
    db.flush()
    _record_ip_history(db, device.id, ip_addr, norm_mac, now)
    record_event(db, device.id, "DEVICE_DISCOVERED", "discovery", snapshot(device))
    return device


def _device_filters(
    query: str | None,
    status: str | None,
    *,
    site: str | None = None,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    floor: str | None = None,
    zone: str | None = None,
    category: str | None = None,
    vendor: str | None = None,
    tag: str | None = None,
    group_id: int | None = None,
):
    filters = []
    if query and query.strip():
        term = query.strip()
        filters.append(or_(*[
            column.icontains(term, autoescape=True)
            for column in (
                Device.ip_address, Device.mac_address,
                Device.hostname, Device.vendor, Device.display_name,
                Device.category, Device.site, Device.location, Device.floor,
                Device.zone, Device.asset_tag, Device.notes,
            )
        ]))
    if status is not None:
        filters.append(Device.status == status)
    if site and site.strip():
        filters.append(Device.site == site.strip())
    if site_id is not None:
        filters.append(Device.site_id == site_id)
    if allowed_site_ids is not None:
        filters.append(Device.site_id.in_(allowed_site_ids))
    if floor and floor.strip():
        filters.append(Device.floor == floor.strip())
    if zone and zone.strip():
        filters.append(Device.zone == zone.strip())
    if category and category.strip():
        filters.append(Device.category == category.strip())
    if vendor and vendor.strip():
        filters.append(Device.vendor == vendor.strip())
    if tag and tag.strip():
        filters.append(
            Device.id.in_(
                select(DeviceTag.device_id).where(DeviceTag.tag == tag.strip())
            )
        )
    if group_id is not None:
        filters.append(
            Device.id.in_(
                select(DeviceGroupMember.device_id).where(DeviceGroupMember.group_id == group_id)
            )
        )
    return filters


def list_devices(
    db: Session,
    limit: int = 100,
    offset: int = 0,
    *,
    query: str | None = None,
    status: str | None = None,
    site: str | None = None,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    floor: str | None = None,
    zone: str | None = None,
    category: str | None = None,
    vendor: str | None = None,
    tag: str | None = None,
    group_id: int | None = None,
    sort: str = "id",
    direction: str = "asc",
) -> list[Device]:
    columns = {
        "id": Device.id,
        "ip": cast(Device.ip_address, INET),
        "hostname": func.lower(Device.hostname),
        "vendor": func.lower(Device.vendor),
        "last_seen": Device.last_seen,
        "status": Device.status,
    }
    column = columns[sort]
    ordering = column.desc() if direction == "desc" else column.asc()
    stmt = (
        select(Device)
        .where(
            *_device_filters(
                query,
                status,
                site=site,
                site_id=site_id,
                allowed_site_ids=allowed_site_ids,
                floor=floor,
                zone=zone,
                category=category,
                vendor=vendor,
                tag=tag,
                group_id=group_id,
            )
        )
        .order_by(ordering.nulls_last(), Device.id.asc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(stmt).all())


def count_devices(
    db: Session,
    *,
    query: str | None = None,
    status: str | None = None,
    site: str | None = None,
    site_id: int | None = None,
    allowed_site_ids: set[int] | None = None,
    floor: str | None = None,
    zone: str | None = None,
    category: str | None = None,
    vendor: str | None = None,
    tag: str | None = None,
    group_id: int | None = None,
) -> int:
    stmt = select(func.count(Device.id)).where(
        *_device_filters(
            query,
            status,
            site=site,
            site_id=site_id,
            allowed_site_ids=allowed_site_ids,
            floor=floor,
            zone=zone,
            category=category,
            vendor=vendor,
            tag=tag,
            group_id=group_id,
        )
    )
    return db.scalar(stmt) or 0
