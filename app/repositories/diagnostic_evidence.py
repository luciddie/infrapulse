"""Read existing monitoring evidence without probing or mutating targets."""
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.service import Service
from app.models.service_check import ServiceCheck
from app.services.diagnostic_evidence import (
    MAX_SERVICES, PassiveDiagnostics, ServiceEvidence, observation,
)


def collect_passive(device_uid: UUID) -> PassiveDiagnostics | None:
    """One bounded, read-only snapshot of current inventory and legacy checks.

    Legacy checks have no captured IP/configuration identity. Their association
    with current inventory is advisory, never proof of current reachability.
    """
    with SessionLocal.begin() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        db.execute(text("SET LOCAL lock_timeout = 500"))
        now = datetime.now(timezone.utc)
        device = db.execute(select(Device.id, Device.device_uid, Device.ip_address)
                            .where(Device.device_uid == device_uid)).one_or_none()
        if device is None:
            return None
        health = db.execute(select(HealthCheck.id, HealthCheck.status,
            HealthCheck.checked_at, HealthCheck.latency_ms, HealthCheck.latency_upper_bound_ms)
            .where(HealthCheck.device_id == device.id)
            .order_by(HealthCheck.checked_at.desc(), HealthCheck.id.desc())
            .limit(1)).one_or_none()
        # Fetch one extra service to report truncation without an unbounded count.
        services = db.execute(select(Service.id, Service.protocol, Service.enabled)
            .where(Service.device_id == device.id)
            .order_by(Service.enabled.desc(), Service.id)
            .limit(MAX_SERVICES + 1)).all()
        evidence = []
        for service in services[:MAX_SERVICES]:
            check = db.execute(select(ServiceCheck.id, ServiceCheck.status,
                ServiceCheck.checked_at, ServiceCheck.latency_ms)
                .where(ServiceCheck.service_id == service.id)
                .order_by(ServiceCheck.checked_at.desc(), ServiceCheck.id.desc())
                .limit(1)).one_or_none()
            evidence.append(ServiceEvidence(service_id=service.id,
                protocol=service.protocol, enabled=service.enabled,
                observation=observation("service_checks", check, now)))
        return PassiveDiagnostics(device_uid=device.device_uid,
            current_ip=device.ip_address, observed_at=now,
            health=observation("health_checks", health, now),
            services=evidence, services_truncated=len(services) > MAX_SERVICES)
