"""Explicit single-device SNMP collection with transactional persistence."""
import asyncio
from dataclasses import dataclass, asdict
from threading import Lock

from app.database import SessionLocal
from app.models.device import Device
from app.repositories.topology import lock_target, record_collection, upsert_interface
from app.services.snmp.collector import collect, DiscoveryResult
from app.services.snmp.config import SnmpConfig


# Process-local single-flight guard; no scheduler or automatic target discovery.
_guard = Lock()
_active = set()


class CollectionBusy(RuntimeError):
    pass


@dataclass(frozen=True)
class SavedDiscovery:
    run_id: int
    interfaces_submitted: int
    result: DiscoveryResult


def _target(device_id: int):
    with SessionLocal() as db:
        device = db.get(Device, device_id)
        if device is None:
            raise ValueError("Device not found")
        return device.device_uid, device.ip_address


def _persist(device_id, uid, ip, config, result):
    with SessionLocal.begin() as db:
        lock_target(db, device_id, uid, ip)
        config.authorize_target(ip)
        # Conservative initial policy: only complete successful snapshots
        # update interfaces. Partial/error runs are recorded without mutations.
        rows = result.interfaces if result.outcome == "success" else ()
        for row in rows:
            upsert_interface(
                db, device_id=device_id, collector="snmp",
                observed_at=result.started_at, **asdict(row),
            )
        run = record_collection(
            db, device_id=device_id, collector="snmp",
            started_at=result.started_at, finished_at=result.finished_at,
            outcome=result.outcome, error_code=result.error_code,
        )
        return SavedDiscovery(run.id, len(rows), result)


def discover_device(device_id: int, config: SnmpConfig) -> SavedDiscovery:
    """Blocking operator entry point; call outside an active asyncio loop.

    No DB transaction spans network I/O. Failed persistence rolls back the
    entire snapshot. A changed target rejects all writes, including run history.
    """
    if not config.enabled:
        raise ValueError("SNMP collection disabled")
    with _guard:
        if _active:
            raise CollectionBusy("SNMP collection already in progress")
        _active.add(device_id)
    try:
        uid, ip = _target(device_id)
        config.authorize_target(ip)
        result = asyncio.run(collect(config, ip))
        return _persist(device_id, uid, ip, config, result)
    finally:
        with _guard:
            _active.discard(device_id)
