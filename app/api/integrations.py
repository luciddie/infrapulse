from ipaddress import IPv4Address, IPv4Network
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.device import Device
from app.models.hotel import HotelRoom, HotelRoomAssignment
from app.models.incident import Incident
from app.models.network_agent import NetworkAgent
from app.models.topology import NeighborObservation, NetworkInterface
from app.security import NetworkPolicyError, enforce_network_policy
import json
from app import __version__
from app.config import settings
from app.services.cudy import cudy_store, ingest_cudy_export
from app.services.notifications_center import (
    SUPPORTED_CHANNELS,
    SUPPORTED_EVENT_TYPES,
    notification_center,
)
from app.services.segmentation_audit import evaluate_segmentation, segmentation_store
from app.services.vendor import get_oui_status

router = APIRouter(prefix="/api", tags=["Integrations & Notifications"])


class NotificationTestRequest(BaseModel):
    channel: Literal["internal", "telegram", "email", "webhook"] = "internal"
    event_type: str = "device_offline"
    title: str = Field(default="InfraPulse Test Notification", max_length=120)
    message: str = Field(default="Cosmos Stay NOC test alert", max_length=500)
    maintenance_active: bool = False
    dry_run: bool = True


class ProbeTargetRequest(BaseModel):
    host: str

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        return str(IPv4Address(value.strip()))


@router.get("/notifications/channels")
def get_notification_channels():
    return {
        "channels": notification_center.channel_status(),
        "supported_events": list(SUPPORTED_EVENT_TYPES),
    }


@router.get("/notifications/history")
def get_notification_history(limit: int = 50):
    bounded = max(1, min(limit, 200))
    return {"notifications": notification_center.list_history(limit=bounded)}


@router.post("/notifications/test")
def send_test_notification(payload: NotificationTestRequest):
    try:
        record = notification_center.dispatch(
            event_type=payload.event_type,
            channel=payload.channel,
            title=payload.title,
            message=payload.message,
            maintenance_active=payload.maintenance_active,
            dry_run=payload.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"notification": record}


@router.get("/integrations/status")
def integrations_status(db: Session = Depends(get_db)):
    try:
        raw_profiles = json.loads(settings.collection_profiles_json.get_secret_value())
        profiles_list = raw_profiles.get("profiles", []) if isinstance(raw_profiles, dict) else []
        routeros_profiles = [p for p in profiles_list if isinstance(p, dict) and p.get("routeros")]
    except Exception:
        routeros_profiles = []
    switches = list(
        db.scalars(
            select(Device).where(Device.category == "Managed Switch").order_by(Device.ip_address.asc())
        )
    )
    routers = list(
        db.scalars(
            select(Device).where(Device.category == "Router").order_by(Device.ip_address.asc())
        )
    )
    return {
        "mikrotik": {
            "mode": "read_only",
            "transport": "ssh_or_export",
            "connection_status": "configured" if routeros_profiles else "unconfigured",
            "profiles_configured": len(routeros_profiles),
            "detected_routers": [
                {"id": r.id, "ip_address": r.ip_address, "hostname": r.hostname, "status": r.status}
                for r in routers
            ],
        },
        "origo": {
            "mode": "read_only_probe_required",
            "transport": "ssh_http_or_export",
            "connection_status": "unconfigured",
            "detected_switches": [
                {
                    "id": s.id,
                    "ip_address": s.ip_address,
                    "hostname": s.hostname,
                    "vendor": s.vendor,
                    "status": s.status,
                }
                for s in switches
            ],
        },
        "cudy": cudy_store.status(db=db),
    }


@router.get("/system/oui-status")
def system_oui_status():
    return get_oui_status()


@router.get("/system/info")
def system_info():
    return {
        "name": "InfraPulse",
        "version": __version__,
        "build_sha": settings.build_sha,
        "deployment_profile": settings.deployment_profile,
        "site_name": settings.site_name,
        "oui": get_oui_status(),
    }


class CudyImportRequest(BaseModel):
    aps: list[dict] = Field(default_factory=list, max_length=1000)


@router.get("/integrations/cudy/status")
def cudy_status(db: Session = Depends(get_db)):
    return cudy_store.status(db=db)


@router.post("/integrations/cudy/import")
def cudy_import(payload: CudyImportRequest, db: Session = Depends(get_db)):
    summary = ingest_cudy_export(db, payload.aps)
    db.commit()
    return summary


class SegmentationAuditRequest(BaseModel):
    expected_vlans: list[dict] = Field(default_factory=list)
    configured_vlans: list[int] = Field(default_factory=list)
    observed_vlans: list[int] = Field(default_factory=list)
    dhcp_networks: list[dict] = Field(default_factory=list)
    hotspot_hosts: list[dict] = Field(default_factory=list)
    management_cidr: str | None = None
    expected_ssids: dict[str, int] | None = None
    observed_aps: list[dict] | None = None

    @field_validator("management_cidr")
    @classmethod
    def validate_management_cidr(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return str(IPv4Network(value.strip(), strict=False))


@router.post("/segmentation/audit")
def run_segmentation_audit(payload: SegmentationAuditRequest, db: Session = Depends(get_db)):
    findings = evaluate_segmentation(
        expected_vlans=payload.expected_vlans,
        configured_vlans=payload.configured_vlans,
        observed_vlans=payload.observed_vlans,
        dhcp_networks=payload.dhcp_networks,
        hotspot_hosts=payload.hotspot_hosts,
        management_cidr=payload.management_cidr,
        expected_ssids=payload.expected_ssids,
        observed_aps=payload.observed_aps,
        db=db,
    )
    db.commit()
    return {"total": len(findings), "findings": findings}


@router.get("/segmentation/findings")
def list_segmentation_findings(db: Session = Depends(get_db)):
    findings = segmentation_store.list_findings(db=db)
    return {"total": len(findings), "findings": findings}


@router.post("/segmentation/findings/{finding_id}/resolve")
def resolve_segmentation_finding(finding_id: str, db: Session = Depends(get_db)):
    item = segmentation_store.resolve_finding(finding_id, db=db)
    if item is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    db.commit()
    return {"finding": item}


@router.post("/integrations/probe-readonly")
def verify_readonly_scope(payload: ProbeTargetRequest):
    try:
        enforce_network_policy(f"{payload.host}/32")
    except NetworkPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "host": payload.host,
        "mode": "read_only",
        "policy_allowed": True,
        "note": "Read-only verification only; no configuration changes permitted.",
    }


@router.get("/reports/summary")
@router.get("/reports/hotel-summary")
def hotel_summary_report(db: Session = Depends(get_db)):
    total_devices = db.scalar(select(func.count()).select_from(Device)) or 0
    online_devices = (
        db.scalar(select(func.count()).select_from(Device).where(Device.status == "online")) or 0
    )
    open_incidents = (
        db.scalar(select(func.count()).select_from(Incident).where(Incident.status == "open")) or 0
    )
    total_rooms = db.scalar(select(func.count()).select_from(HotelRoom)) or 0
    room_assignments = db.scalar(select(func.count()).select_from(HotelRoomAssignment)) or 0
    total_agents = db.scalar(select(func.count()).select_from(NetworkAgent)) or 0

    category_rows = db.execute(
        select(Device.category, func.count()).group_by(Device.category)
    ).all()
    categories = {cat or "Unclassified": count for cat, count in category_rows}

    return {
        "site": settings.site_name,
        "deployment_profile": settings.deployment_profile,
        "hotel": settings.site_name,
        "total_devices": total_devices,
        "online_devices": online_devices,
        "open_incidents": open_incidents,
        "total_rooms": total_rooms,
        "room_assignments": room_assignments,
        "total_agents": total_agents,
        "categories": categories,
    }


@router.get("/topology/chains")
def physical_topology_chains(db: Session = Depends(get_db)):
    """Build factual MikroTik -> Switch -> Endpoint chains without fabricating links."""
    observations = list(db.scalars(select(NeighborObservation)))
    assignments = list(
        db.scalars(
            select(HotelRoomAssignment).where(
                HotelRoomAssignment.device_id.is_not(None),
                HotelRoomAssignment.switch_ip.is_not(None),
            )
        )
    )
    devices_by_id = {d.id: d for d in db.scalars(select(Device))}
    interfaces_by_id = {iface.id: iface for iface in db.scalars(select(NetworkInterface))}
    chains: list[dict] = []

    for obs in observations:
        local_iface = interfaces_by_id.get(obs.local_interface_id)
        local_dev = devices_by_id.get(local_iface.device_id) if local_iface else None
        remote_dev = devices_by_id.get(obs.remote_device_id) if obs.remote_device_id else None
        chains.append(
            {
                "source_node": (
                    local_dev.ip_address
                    if local_dev
                    else (local_iface.name if local_iface else str(obs.local_interface_id))
                ),
                "source_category": local_dev.category if local_dev else None,
                "target_node": (
                    remote_dev.ip_address
                    if remote_dev
                    else (obs.remote_management_address or obs.remote_system_name or obs.remote_chassis_id)
                ),
                "target_category": remote_dev.category if remote_dev else None,
                "switch_port": local_iface.name if local_iface else obs.remote_port_id,
                "vlan": None,
                "source": obs.protocol,
                "confidence": 0.95 if obs.remote_device_id else 0.7,
                "verification_status": "verified" if obs.remote_device_id else "inferred",
                "first_seen": obs.first_seen.isoformat() if obs.first_seen else None,
                "last_seen": obs.last_seen.isoformat() if obs.last_seen else None,
            }
        )

    for assign in assignments:
        dev = devices_by_id.get(assign.device_id)
        if dev is None:
            continue
        chains.append(
            {
                "source_node": assign.switch_ip,
                "source_category": "Managed Switch",
                "target_node": dev.ip_address,
                "target_category": dev.category,
                "switch_port": assign.switch_port,
                "vlan": None,
                "source": assign.source,
                "confidence": 0.9 if assign.verified_at else 0.6,
                "verification_status": "verified" if assign.verified_at else "inferred",
                "first_seen": assign.created_at.isoformat() if assign.created_at else None,
                "last_seen": (assign.verified_at or assign.updated_at).isoformat() if (assign.verified_at or assign.updated_at) else None,
            }
        )

    return {"total": len(chains), "chains": chains}
