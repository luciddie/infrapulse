import csv
import io
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.device import Device
from app.models.hotel import HotelRoom, HotelRoomAssignment
from app.repositories.devices import normalize_mac
from app.services.device_classifier import classify_signals, apply_classification


def upsert_hotel_room(
    db: Session,
    *,
    hotel_name: str = "Cosmos Stay",
    building: str = "Main",
    section: str | None = None,
    floor: str = "1",
    room_number: str,
    zone: str | None = None,
    notes: str | None = None,
) -> HotelRoom:
    room = db.scalar(
        select(HotelRoom).where(
            HotelRoom.building == building.strip(),
            HotelRoom.room_number == room_number.strip(),
        )
    )
    if room is None:
        room = HotelRoom(
            hotel_name=hotel_name.strip() or "Cosmos Stay",
            building=building.strip() or "Main",
            section=section.strip() if section else None,
            floor=floor.strip() or "1",
            room_number=room_number.strip(),
            zone=zone.strip() if zone else None,
            notes=notes,
        )
        db.add(room)
        db.flush()
    else:
        if section is not None:
            room.section = section.strip() or None
        if floor:
            room.floor = floor.strip()
        if zone is not None:
            room.zone = zone.strip() or None
        if notes is not None:
            room.notes = notes
        db.flush()
    return room


def assign_device_to_room(
    db: Session,
    *,
    room: HotelRoom,
    role: str,
    mac_address: str | None = None,
    device_id: int | None = None,
    switch_ip: str | None = None,
    switch_port: str | None = None,
    source: str = "manual",
    notes: str | None = None,
) -> HotelRoomAssignment:
    norm_mac = normalize_mac(mac_address)
    device = db.get(Device, device_id) if device_id else None
    if device is None and norm_mac:
        device = db.scalar(select(Device).where(Device.mac_address == norm_mac))

    existing = None
    if norm_mac:
        existing = db.scalar(
            select(HotelRoomAssignment).where(
                HotelRoomAssignment.room_id == room.id,
                HotelRoomAssignment.mac_address == norm_mac,
            )
        )
    elif device is not None:
        existing = db.scalar(
            select(HotelRoomAssignment).where(
                HotelRoomAssignment.room_id == room.id,
                HotelRoomAssignment.device_id == device.id,
            )
        )

    now = datetime.now(timezone.utc)
    if existing is None:
        existing = HotelRoomAssignment(
            room_id=room.id,
            device_id=device.id if device else None,
            mac_address=norm_mac or (device.mac_address if device else None),
            role=role,
            switch_ip=switch_ip,
            switch_port=switch_port,
            source=source,
            notes=notes,
            verified_at=now if device else None,
        )
        db.add(existing)
    else:
        existing.role = role
        existing.device_id = device.id if device else existing.device_id
        existing.switch_ip = switch_ip or existing.switch_ip
        existing.switch_port = switch_port or existing.switch_port
        existing.source = source
        if notes is not None:
            existing.notes = notes
        if device is not None:
            existing.verified_at = now

    if device is not None:
        if not device.site:
            device.site = room.hotel_name
        if not device.floor:
            device.floor = room.floor
        if not device.location:
            device.location = f"{room.building} / Room {room.room_number}"
        if not device.zone and room.zone:
            device.zone = room.zone
        if not device.classification_manual:
            apply_classification(
                device,
                classify_signals(
                    vendor=device.vendor,
                    hostname=device.hostname,
                    inventory_role=role,
                ),
            )
    db.flush()
    return existing


def bind_unlinked_assignments_by_mac(db: Session) -> int:
    """Bind pending MAC-based room assignments to discovered devices by exact MAC."""
    unlinked = list(
        db.scalars(
            select(HotelRoomAssignment).where(
                HotelRoomAssignment.device_id.is_(None),
                HotelRoomAssignment.mac_address.is_not(None),
            )
        )
    )
    bound = 0
    now = datetime.now(timezone.utc)
    for item in unlinked:
        dev = db.scalar(select(Device).where(Device.mac_address == item.mac_address))
        if dev is None:
            continue
        room = db.get(HotelRoom, item.room_id)
        item.device_id = dev.id
        item.verified_at = now
        if room is not None:
            if not dev.site:
                dev.site = room.hotel_name
            if not dev.floor:
                dev.floor = room.floor
            if not dev.location:
                dev.location = f"{room.building} / Room {room.room_number}"
        if not dev.classification_manual:
            apply_classification(
                dev,
                classify_signals(
                    vendor=dev.vendor,
                    hostname=dev.hostname,
                    inventory_role=item.role,
                ),
            )
        bound += 1
    db.flush()
    return bound


def import_hotel_csv(db: Session, csv_text: str) -> dict:
    reader = csv.DictReader(io.StringIO(csv_text))
    rooms_touched: set[int] = set()
    assignments_created = 0
    rows_processed = 0

    for row in reader:
        room_number = (row.get("room_number") or row.get("room") or "").strip()
        if not room_number:
            continue
        rows_processed += 1
        room = upsert_hotel_room(
            db,
            hotel_name=(row.get("hotel") or row.get("hotel_name") or "Cosmos Stay"),
            building=(row.get("building") or "Main"),
            section=row.get("section"),
            floor=(row.get("floor") or "1"),
            room_number=room_number,
            zone=row.get("zone"),
            notes=row.get("notes"),
        )
        rooms_touched.add(room.id)

        raw_role = (row.get("role") or "other").strip().lower()
        role = raw_role if raw_role in {"tv", "ip_phone", "access_point", "iot", "switch", "other"} else "other"
        mac = row.get("mac_address") or row.get("mac")
        if mac or row.get("switch_port"):
            assign_device_to_room(
                db,
                room=room,
                role=role,
                mac_address=mac,
                switch_ip=(row.get("switch_ip") or "").strip() or None,
                switch_port=(row.get("switch_port") or "").strip() or None,
                source="csv_import",
                notes=row.get("notes"),
            )
            assignments_created += 1

    bound = bind_unlinked_assignments_by_mac(db)
    return {
        "rows_processed": rows_processed,
        "rooms_count": len(rooms_touched),
        "assignments_count": assignments_created,
        "mac_bindings_resolved": bound,
    }


def serialize_room_card(db: Session, room: HotelRoom) -> dict:
    assignments = list(
        db.scalars(
            select(HotelRoomAssignment).where(HotelRoomAssignment.room_id == room.id)
        )
    )
    items = []
    for a in assignments:
        dev = db.get(Device, a.device_id) if a.device_id else None
        items.append(
            {
                "id": a.id,
                "role": a.role,
                "mac_address": a.mac_address or (dev.mac_address if dev else None),
                "device_id": a.device_id,
                "ip_address": dev.ip_address if dev else None,
                "hostname": dev.hostname if dev else None,
                "vendor": dev.vendor if dev else None,
                "status": dev.status if dev else "unlinked",
                "last_seen": dev.last_seen.isoformat() if dev and dev.last_seen else None,
                "switch_ip": a.switch_ip,
                "switch_port": a.switch_port,
                "source": a.source,
                "notes": a.notes,
            }
        )
    return {
        "id": room.id,
        "hotel_name": room.hotel_name,
        "building": room.building,
        "section": room.section,
        "floor": room.floor,
        "room_number": room.room_number,
        "zone": room.zone,
        "notes": room.notes,
        "devices": items,
    }
