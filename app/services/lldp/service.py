"""Explicit LLDP collection and transactional evidence persistence."""
import asyncio
from dataclasses import dataclass
from datetime import timedelta

from app.database import SessionLocal
from app.repositories.topology import lock_target, record_collection, upsert_neighbor
from app.services.snmp.config import SnmpConfig
from app.services.snmp.service import _guard, _active, _target, CollectionBusy
from app.services.lldp.collector import collect_neighbors, LldpResult
from app.services.lldp.resolver import resolve_local_interface, resolve_remote_device


@dataclass(frozen=True)
class SavedNeighbors:
    run_id: int
    outcome: str
    observations_submitted: int
    unmapped_ports: int
    unresolved_neighbors: int


def _persist(device_id, uid, ip, config, result: LldpResult,
             freshness_seconds: int, expiry_seconds: int) -> SavedNeighbors:
    with SessionLocal.begin() as db:
        lock_target(db, device_id, uid, ip)
        config.authorize_target(ip)
        cutoff = result.started_at - timedelta(seconds=freshness_seconds)
        outcome, code = result.outcome, result.error_code
        submitted = unmapped = unresolved = 0
        # Do not refresh stale evidence from a failed or incomplete table walk.
        if outcome == "success":
            evidence = {}
            for neighbor in result.neighbors:
                port = resolve_local_interface(db, device_id, neighbor.local_port,
                                               fresh_after=cutoff)
                if port is None:
                    unmapped += 1
                    continue
                key = (port.id, neighbor.remote_chassis_id, neighbor.remote_port_id)
                if key in evidence and evidence[key] != neighbor:
                    outcome, code = "partial", "protocol"
                    break
                evidence[key] = neighbor
            if unmapped:
                outcome, code = "partial", "protocol"
            if outcome == "success":
                for (port_id, chassis, remote_port), neighbor in evidence.items():
                    remote_id = resolve_remote_device(db, device_id, neighbor,
                                                      fresh_after=cutoff)
                    if remote_id is None:
                        unresolved += 1
                    upsert_neighbor(
                        db, local_interface_id=port_id, protocol="lldp",
                        remote_chassis_id=chassis, remote_port_id=remote_port,
                        remote_system_name=neighbor.remote_system_name,
                        remote_management_address=neighbor.remote_management_address,
                        remote_device_id=remote_id, observed_at=result.started_at,
                        expires_at=result.started_at + timedelta(seconds=expiry_seconds),
                    )
                    submitted += 1
        run = record_collection(
            db, device_id=device_id, collector="lldp",
            started_at=result.started_at, finished_at=result.finished_at,
            outcome=outcome, error_code=code,
        )
        return SavedNeighbors(run.id, outcome, submitted, unmapped, unresolved)


def discover_neighbors(device_id: int, config: SnmpConfig, *,
                       freshness_seconds: int = 300,
                       expiry_seconds: int = 300) -> SavedNeighbors:
    """Blocking operator entry point; no automatic polling or network writes.

    Expiration is an operator observation-age policy, not advertised LLDP TTL.
    Missing neighbors age out naturally; empty and failed walks never delete rows.
    Shares the process-local single-flight guard with SNMP interface discovery.
    """
    if not config.enabled:
        raise ValueError("SNMP collection disabled")
    if (type(freshness_seconds) is not int or type(expiry_seconds) is not int
            or not 1 <= freshness_seconds <= 86400
            or not 1 <= expiry_seconds <= 86400):
        raise ValueError("Invalid LLDP freshness policy")
    with _guard:
        if _active:
            raise CollectionBusy("Network collection already in progress")
        _active.add(device_id)
    try:
        uid, ip = _target(device_id)
        config.authorize_target(ip)
        result = asyncio.run(collect_neighbors(config, ip))
        return _persist(device_id, uid, ip, config, result,
                        freshness_seconds, expiry_seconds)
    finally:
        with _guard:
            _active.discard(device_id)
