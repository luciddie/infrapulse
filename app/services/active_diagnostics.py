"""Single-target, opt-in operator probes; no monitoring state changes."""
from datetime import datetime, timezone
from ipaddress import IPv4Address
from threading import BoundedSemaphore
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text

from app.config import settings
from app.database import SessionLocal
from app.models.device import Device
from app.models.service import Service
from app.security import enforce_network_policy, RateLimiter
from app.services.icmp import ping_host
from app.services.tcp_checker import check_tcp


_slots = BoundedSemaphore(2)
_budget = RateLimiter()


class ProbeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]
    service_id: int | None = Field(default=None, gt=0)


class ProbeResult(BaseModel):
    device_uid: UUID
    ip_address: str
    service_id: int | None
    protocol: str
    status: str
    latency_ms: float | None = None
    status_code: int | None = None
    observed_at: datetime


class ProbeRejected(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail


def run_probe(device_uid: UUID, request: ProbeRequest) -> ProbeResult:
    if not (settings.active_diagnostics_enabled and settings.api_auth_enabled
            and settings.network_policy_enabled):
        raise ProbeRejected(403, "active_diagnostics_disabled")
    if not _slots.acquire(blocking=False):
        raise ProbeRejected(429, "probe_capacity_exceeded")
    try:
        permitted, _ = _budget.check("active-probes", 12, 60)
        if not permitted:
            raise ProbeRejected(429, "probe_rate_exceeded")
        with SessionLocal.begin() as db:
            db.execute(text("SET LOCAL statement_timeout = 3000"))
            db.execute(text("SET LOCAL lock_timeout = 500"))
            device = db.scalar(select(Device).where(
                Device.device_uid == device_uid).with_for_update())
            if device is None:
                raise ProbeRejected(404, "device_not_found")
            try:
                address = IPv4Address(device.ip_address)
                if (address.is_global or address.is_loopback or address.is_link_local
                        or address.is_multicast or address.is_unspecified
                        or address.is_reserved):
                    raise ValueError("unsupported target")
                ip = str(address)
                enforce_network_policy(ip)
            except ValueError:
                raise ProbeRejected(403, "target_not_allowed") from None
            service = None
            if request.service_id is not None:
                service = db.scalar(select(Service).where(
                    Service.id == request.service_id,
                    Service.device_id == device.id,
                    Service.enabled.is_(True)).with_for_update())
                if service is None:
                    raise ProbeRejected(404, "service_not_found")
            protocol = service.protocol if service else "icmp"
            port = service.port if service else None
            timeout = service.timeout_seconds if service else None
            if protocol == "icmp":
                raw = ping_host(ip)
            elif protocol == "tcp":
                raw = check_tcp(ip, service.port, timeout=min(service.timeout_seconds, 3.0))
            elif protocol == "http":
                raise ProbeRejected(422, "http_probe_unavailable")
            else:
                raise ProbeRejected(422, "unsupported_protocol")
            db.refresh(device)
            if device.device_uid != device_uid or device.ip_address != ip:
                raise ProbeRejected(409, "target_changed")
            if service is not None:
                db.refresh(service)
                if (service.device_id != device.id or not service.enabled
                        or service.protocol != protocol or service.port != port
                        or service.timeout_seconds != timeout):
                    raise ProbeRejected(409, "target_changed")
            return ProbeResult(device_uid=device_uid, ip_address=ip,
                               service_id=request.service_id, protocol=protocol,
                               status=raw["status"], latency_ms=raw.get("latency_ms"),
                               status_code=raw.get("status_code"),
                               observed_at=datetime.now(timezone.utc))
    finally:
        _slots.release()
