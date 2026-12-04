"""Explicit RouterOS snapshot collection and transactional persistence."""
import asyncio
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from app.database import SessionLocal
from app.repositories.interface_samples import record_interface_sample
from app.services.routeros.counters import RouterCounters, normalize_counters
from app.repositories.topology import lock_target, record_collection, upsert_interface, upsert_neighbor
from app.services.snmp.service import _guard, _active, _target, CollectionBusy
from app.services.routeros.config import RouterOsConfig
from app.services.routeros.client import open_client, RouterOsFailure
from app.services.routeros.resources import collect_resources, SystemResources
from app.services.routeros.interfaces import collect_interfaces, InterfaceSnapshot
from app.services.routeros.neighbors import collect_neighbors, NeighborSnapshot
from app.services.lldp.normalizer import LocalPort, Neighbor
from app.services.lldp.resolver import resolve_remote_device


@dataclass(frozen=True)
class RouterSnapshot:
    started_at: datetime
    finished_at: datetime
    outcome: Literal["success", "partial", "error"]
    error_code: str | None
    resources: SystemResources | None
    interfaces: InterfaceSnapshot | None
    neighbors: NeighborSnapshot | None
    counters: tuple[RouterCounters, ...] = ()


@dataclass(frozen=True)
class SavedRouter:
    run_id: int
    interfaces_submitted: int
    neighbors_submitted: int
    snapshot: RouterSnapshot


async def collect_router(config: RouterOsConfig, target: str, *, include_counters: bool = False) -> RouterSnapshot:
    config.authorize_target(target)
    started = datetime.now(timezone.utc)
    resources = interfaces = neighbors = None
    counters = ()
    code = None
    try:
        async with open_client(config, target) as client:
            resources = await collect_resources(client)
            interfaces = await collect_interfaces(client)
            if include_counters:
                counters = normalize_counters(await client.read("interface_counters"), interfaces.interfaces)
            neighbors = await collect_neighbors(client, (row.name for row in interfaces.interfaces))
        if (not interfaces.interfaces or neighbors.rejected
                or any(row.admin_status == "unknown" or row.oper_status == "unknown"
                       for row in interfaces.interfaces)):
            code = "protocol"
    except RouterOsFailure as exc:
        code = str(exc)
        if code not in ("timeout", "authentication", "transport", "protocol", "limit", "unsupported"):
            code = "transport"
    outcome = "success" if code is None else "partial" if resources is not None else "error"
    return RouterSnapshot(started, datetime.now(timezone.utc), outcome, code,
                          resources, interfaces, neighbors, counters if outcome == "success" else ())


def _persist(device_id, uid, ip, config, snapshot, freshness_seconds, expiry_seconds):
    with SessionLocal.begin() as db:
        lock_target(db, device_id, uid, ip)
        config.authorize_target(ip)
        ports = {}
        submitted = 0
        if snapshot.outcome == "success":
            counters = {item.interface_key: item for item in snapshot.counters}
            uptime = snapshot.resources.uptime_seconds if snapshot.resources else None
            ticks = uptime * 100 if uptime is not None and 0 <= uptime * 100 <= 2**32 - 1 else None
            for row in snapshot.interfaces.interfaces:
                port = upsert_interface(
                    db, device_id=device_id, collector="routeros",
                    interface_key=row.interface_key, name=row.name,
                    description=row.description, mac_address=row.mac_address,
                    admin_status=row.admin_status, oper_status=row.oper_status,
                    speed_bps=row.speed_bps, observed_at=snapshot.started_at,
                )
                metrics = counters.get(row.interface_key)
                if metrics is not None:
                    values = asdict(metrics)
                    values.pop("interface_key")
                    record_interface_sample(db, interface_id=port.id, collected_at=snapshot.started_at,
                        interface_name=row.name, mac_address=row.mac_address, speed_bps=row.speed_bps,
                        admin_status=row.admin_status, oper_status=row.oper_status,
                        uptime_ticks=ticks, counter_discontinuity=None, **values)
                if port.last_seen == snapshot.started_at:
                    ports[row.name] = port.id
            cutoff = snapshot.started_at - timedelta(seconds=freshness_seconds)
            # RouterOS cache may combine several protocols. Keep separate
            # provenance and never use this cache for reciprocal LLDP proof.
            evidence = {}
            ambiguous = set()
            for row in snapshot.neighbors.neighbors:
                if row.local_interface not in ports:
                    continue
                # IP-only cache rows have no stable chassis identity.
                if row.remote_mac is None:
                    continue
                chassis = "mac:" + row.remote_mac
                # Interface name is advertised metadata, not typed LLDP port ID.
                raw = row.remote_interface
                remote_port = "name:" + raw if raw and len(raw) <= 250 else "unknown"
                key = (ports[row.local_interface], chassis, remote_port)
                if key in evidence and evidence[key] != row:
                    ambiguous.add(key)
                evidence[key] = row
            for key, row in evidence.items():
                if key in ambiguous:
                    continue
                port_id, chassis, remote_port = key
                address = row.remote_addresses[0] if len(row.remote_addresses) == 1 else None
                remote_id = None
                if len(row.remote_addresses) <= 1:
                    candidate = Neighbor(LocalPort(1, 5, row.local_interface.encode(), None),
                                         chassis, remote_port, row.remote_system_name, address)
                    remote_id = resolve_remote_device(db, device_id, candidate, fresh_after=cutoff)
                upsert_neighbor(
                    db, local_interface_id=port_id, protocol="routeros",
                    remote_chassis_id=chassis, remote_port_id=remote_port,
                    remote_system_name=row.remote_system_name,
                    remote_management_address=address, remote_device_id=remote_id,
                    observed_at=snapshot.started_at,
                    expires_at=snapshot.started_at + timedelta(seconds=expiry_seconds),
                )
                submitted += 1
        run = record_collection(
            db, device_id=device_id, collector="routeros",
            started_at=snapshot.started_at, finished_at=snapshot.finished_at,
            outcome=snapshot.outcome, error_code=snapshot.error_code,
        )
        return SavedRouter(run.id, len(ports), submitted, snapshot)


def discover_router(device_id: int, config: RouterOsConfig, *,
                    freshness_seconds: int = 300, expiry_seconds: int = 300,
                    include_counters: bool = False,
                    expected_identity: tuple[UUID, str] | None = None) -> SavedRouter:
    """Explicit blocking collection; no network writes or automatic polling."""
    if not config.enabled:
        raise ValueError("RouterOS collection disabled")
    if (type(freshness_seconds) is not int or type(expiry_seconds) is not int
            or not 1 <= freshness_seconds <= 86400 or not 1 <= expiry_seconds <= 86400):
        raise ValueError("Invalid RouterOS freshness policy")
    with _guard:
        if _active:
            raise CollectionBusy("Network collection already in progress")
        _active.add(device_id)
    try:
        uid, ip = _target(device_id, expected_identity) if expected_identity is not None else _target(device_id)
        config.authorize_target(ip)
        snapshot = asyncio.run(collect_router(config, ip, include_counters=True) if include_counters else collect_router(config, ip))
        return _persist(device_id, uid, ip, config, snapshot, freshness_seconds, expiry_seconds)
    finally:
        with _guard:
            _active.discard(device_id)
