from datetime import datetime, timezone

from sqlalchemy import select, func, or_, cast
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert

from app.models.device import Device


def get_device_by_ip(
    db: Session,
    ip_address: str
) -> Device | None:
    return db.scalar(
        select(Device).where(
            Device.ip_address == ip_address
        )
    )


def upsert_device(
    db: Session,
    data: dict
) -> Device:
    now = datetime.now(timezone.utc)

    stmt = insert(Device).values(
        ip_address=data["ip"],
        mac_address=data.get("mac"),
        hostname=data.get("hostname"),
        vendor=data.get("vendor"),
        status="online",
        first_seen=now,
        last_seen=now
    )

    stmt = stmt.on_conflict_do_update(
        index_elements=[Device.ip_address],
        set_={
            "mac_address": func.coalesce(
                stmt.excluded.mac_address,
                Device.mac_address
            ),
            "hostname": func.coalesce(
                stmt.excluded.hostname,
                Device.hostname
            ),
            "vendor": func.coalesce(
                stmt.excluded.vendor,
                Device.vendor
            ),
            "status": "online",
            "last_seen": now,
            "updated_at": now
        }
    ).returning(Device)

    return db.scalars(
        stmt,
        execution_options={"populate_existing": True}
    ).one()


def _device_filters(query: str | None, status: str | None):
    filters = []
    if query and query.strip():
        term = query.strip()
        filters.append(or_(*[
            column.icontains(term, autoescape=True)
            for column in (
                Device.ip_address, Device.mac_address,
                Device.hostname, Device.vendor, Device.display_name,
                Device.category, Device.location, Device.floor,
                Device.zone, Device.asset_tag, Device.notes,
            )
        ]))
    if status is not None:
        filters.append(Device.status == status)
    return filters


def list_devices(
    db: Session,
    limit: int = 100,
    offset: int = 0,
    *,
    query: str | None = None,
    status: str | None = None,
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
        .where(*_device_filters(query, status))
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
) -> int:
    stmt = select(func.count(Device.id)).where(
        *_device_filters(query, status)
    )
    return db.scalar(stmt) or 0
