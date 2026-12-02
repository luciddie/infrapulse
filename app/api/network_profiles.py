"""Saved discovery settings; never execute network probes."""
from ipaddress import IPv4Network, IPv4Address

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.network_profile import NetworkProfile
from app.security import NetworkPolicyError, enforce_network_policy

router = APIRouter(prefix="/api/network-profiles", tags=["Network profiles"])


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    network: str = Field(min_length=1, max_length=32)
    interface_ip: str | None = Field(default=None, max_length=15)
    description: str | None = Field(default=None, max_length=2000)
    workers: int = Field(default=8, ge=1, le=16)
    resolve_dns: bool = False

    @field_validator("network")
    @classmethod
    def validate_network(cls, value):
        net = IPv4Network(value, strict=True)
        if net.num_addresses > 4096:
            raise ValueError("Maximum supported network size is /20")
        return str(net)

    @field_validator("interface_ip")
    @classmethod
    def validate_interface(cls, value):
        return str(IPv4Address(value)) if value else None

    @field_validator("name", "description")
    @classmethod
    def validate_text(cls, value):
        if value is not None and "\x00" in value:
            raise ValueError("Null characters are not allowed")
        return value


def serialize(profile):
    return {key: getattr(profile, key) for key in (
        "id", "name", "network", "interface_ip", "description", "workers",
        "resolve_dns", "created_at", "updated_at"
    )}


def validate_scope(payload):
    try:
        enforce_network_policy(payload.network)
    except NetworkPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def commit(db, profile):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Profile name already exists") from exc
    db.refresh(profile)
    return serialize(profile)


@router.get("")
def list_profiles(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(NetworkProfile).order_by(
        NetworkProfile.name, NetworkProfile.id).offset(offset).limit(limit)).all()
    return {"total": db.scalar(select(func.count(NetworkProfile.id))),
            "limit": limit, "offset": offset,
            "profiles": [serialize(row) for row in rows]}


@router.post("", status_code=201)
def create_profile(payload: ProfileInput, db: Session = Depends(get_db)):
    validate_scope(payload)
    profile = NetworkProfile(**payload.model_dump())
    db.add(profile)
    return commit(db, profile)


@router.put("/{profile_id}")
def replace_profile(profile_id: int, payload: ProfileInput, db: Session = Depends(get_db)):
    validate_scope(payload)
    profile = db.scalar(select(NetworkProfile).where(
        NetworkProfile.id == profile_id).with_for_update())
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    for field, value in payload.model_dump().items():
        setattr(profile, field, value)
    return commit(db, profile)


@router.delete("/{profile_id}", status_code=204)
def delete_profile(profile_id: int, db: Session = Depends(get_db)):
    profile = db.scalar(select(NetworkProfile).where(
        NetworkProfile.id == profile_id).with_for_update())
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    db.delete(profile)
    db.commit()
