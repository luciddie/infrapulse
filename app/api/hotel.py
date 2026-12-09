from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.models.hotel import HotelRoom, HotelRoomAssignment
from app.repositories import hotel as repo
from app.services.device_classifier import (
    VALID_CATEGORIES,
    ClassificationResult,
    apply_classification,
    classify_all_devices,
    enrich_vendors_from_oui,
    evaluate_tv_evidence,
)

router = APIRouter(prefix="/api/hotel", tags=["Hotel Room Mapping"])
classify_router = APIRouter(prefix="/api/devices", tags=["Device Intelligence"])


class HotelRoomCreateRequest(BaseModel):
    hotel_name: str = Field(default="Cosmos Stay", max_length=120)
    building: str = Field(default="Main", max_length=80)
    section: str | None = Field(default=None, max_length=80)
    floor: str = Field(default="1", max_length=40)
    room_number: str = Field(..., min_length=1, max_length=40)
    zone: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)


class RoomAssignRequest(BaseModel):
    role: Literal["tv", "ip_phone", "access_point", "iot", "switch", "other"] = "other"
    mac_address: str | None = Field(default=None, max_length=32)
    device_id: int | None = None
    switch_ip: str | None = Field(default=None, max_length=45)
    switch_port: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=2000)


class HotelImportCsvRequest(BaseModel):
    csv_content: str = Field(..., min_length=1, max_length=1_500_000)


class ManualClassificationRequest(BaseModel):
    category: str = Field(..., min_length=2, max_length=80)
    device_model: str | None = Field(default=None, max_length=120)


@router.get("/rooms")
def list_rooms(
    floor: str | None = None,
    building: str | None = None,
    q: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    stmt = select(HotelRoom)
    if floor:
        stmt = stmt.where(HotelRoom.floor == floor)
    if building:
        stmt = stmt.where(HotelRoom.building == building)
    if q:
        stmt = stmt.where(HotelRoom.room_number.ilike(f"%{q.strip()}%"))
    stmt = stmt.order_by(HotelRoom.building.asc(), HotelRoom.floor.asc(), HotelRoom.room_number.asc())
    all_rooms = list(db.scalars(stmt))
    sliced = all_rooms[offset : offset + max(1, min(limit, 500))]
    return {
        "total": len(all_rooms),
        "rooms": [repo.serialize_room_card(db, r) for r in sliced],
    }


@router.post("/rooms", status_code=201)
def create_or_update_room(payload: HotelRoomCreateRequest, db: Session = Depends(get_db)):
    room = repo.upsert_hotel_room(
        db,
        hotel_name=payload.hotel_name,
        building=payload.building,
        section=payload.section,
        floor=payload.floor,
        room_number=payload.room_number,
        zone=payload.zone,
        notes=payload.notes,
    )
    db.commit()
    return {"room": repo.serialize_room_card(db, room)}


@router.get("/rooms/{room_id}")
def get_room(room_id: int, db: Session = Depends(get_db)):
    room = db.get(HotelRoom, room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found")
    return {"room": repo.serialize_room_card(db, room)}


@router.post("/rooms/{room_id}/assign")
def assign_device(room_id: int, payload: RoomAssignRequest, db: Session = Depends(get_db)):
    room = db.get(HotelRoom, room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Room not found")
    if not payload.mac_address and not payload.device_id:
        raise HTTPException(status_code=400, detail="Provide mac_address or device_id")
    repo.assign_device_to_room(
        db,
        room=room,
        role=payload.role,
        mac_address=payload.mac_address,
        device_id=payload.device_id,
        switch_ip=payload.switch_ip,
        switch_port=payload.switch_port,
        source="manual",
        notes=payload.notes,
    )
    db.commit()
    return {"room": repo.serialize_room_card(db, room)}


@router.post("/import")
def import_registry_csv(payload: HotelImportCsvRequest, db: Session = Depends(get_db)):
    summary = repo.import_hotel_csv(db, payload.csv_content)
    db.commit()
    return summary


@router.post("/bind-macs")
def bind_macs(db: Session = Depends(get_db)):
    bound = repo.bind_unlinked_assignments_by_mac(db)
    db.commit()
    return {"mac_bindings_resolved": bound}


@classify_router.post("/classify")
def classify_devices_endpoint(db: Session = Depends(get_db)):
    summary = classify_all_devices(db)
    db.commit()
    return summary


@classify_router.post("/enrich-vendors")
def enrich_vendors_endpoint(reclassify: bool = True, db: Session = Depends(get_db)):
    summary = enrich_vendors_from_oui(db, reclassify=reclassify)
    db.commit()
    return summary


@router.get("/sber-tv-candidates")
def list_sber_tv_candidates(db: Session = Depends(get_db)):
    devices = list(
        db.scalars(
            select(Device)
            .where(
                (Device.category == "Smart TV")
                | (Device.vendor.ilike("%shiyuan%"))
                | (Device.category == "Unknown")
                | (Device.category.is_(None))
            )
            .order_by(Device.ip_address.asc())
        )
    )
    assignments = {
        a.device_id: a
        for a in db.scalars(select(HotelRoomAssignment).where(HotelRoomAssignment.device_id.is_not(None)))
    }
    rooms_by_id = {r.id: r for r in db.scalars(select(HotelRoom))}
    candidates = []
    for dev in devices:
        assign = assignments.get(dev.id)
        room = rooms_by_id.get(assign.room_id) if assign else None
        candidates.append(
            evaluate_tv_evidence(
                dev,
                inventory_role=assign.role if assign else None,
                switch_ip=assign.switch_ip if assign else None,
                switch_port=assign.switch_port if assign else None,
                room_number=room.room_number if room else None,
            )
        )
    return {
        "total": len(candidates),
        "confirmed": sum(1 for c in candidates if c["tv_state"] == "Confirmed TV"),
        "probable": sum(1 for c in candidates if c["tv_state"] == "Probable TV"),
        "unidentified": sum(1 for c in candidates if c["tv_state"] == "Unidentified Device"),
        "candidates": candidates,
    }


@classify_router.put("/{device_id}/classification")
def set_manual_classification(
    device_id: int,
    payload: ManualClassificationRequest,
    db: Session = Depends(get_db),
):
    if payload.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Unsupported device category")
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    device.classification_manual = True
    apply_classification(
        device,
        ClassificationResult(
            category=payload.category,
            confidence=1.0,
            source="manual",
            device_model=payload.device_model,
        ),
        force_manual=True,
    )
    db.commit()
    return {
        "id": device.id,
        "category": device.category,
        "device_model": device.device_model,
        "classification_confidence": device.classification_confidence,
        "classification_source": device.classification_source,
        "classification_manual": device.classification_manual,
    }
