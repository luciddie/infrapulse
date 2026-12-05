"""VLAN collection persistence. Caller owns transactions; no network I/O."""
from datetime import datetime, timedelta
from ipaddress import IPv4Address
from uuid import uuid4

from sqlalchemy import select

from app.models.vlan_inventory import VlanInventoryRecord
from app.repositories.topology import lock_target
from app.services.routeros.vlan_inventory import SCHEMA_VERSION, VlanObservation

STALE_AFTER = timedelta(minutes=10)
ERROR_CODES = frozenset(("timeout", "authentication", "transport", "protocol",
    "unsupported", "limit", "identity_changed", "denied", "interrupted", "storage", "tls_config"))


def _aware(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Invalid VLAN observation timestamp")


def _locked(db, uid):
    return db.scalar(select(VlanInventoryRecord).where(
        VlanInventoryRecord.device_uid == uid).with_for_update()
        .execution_options(populate_existing=True))


def reserve_attempt(db, *, device_id, device_uid, expected_ip, now, interval_seconds):
    _aware(now)
    if type(interval_seconds) is not int or not 60 <= interval_seconds <= 86400:
        raise ValueError("Invalid VLAN collection interval")
    ip = str(IPv4Address(expected_ip))
    lock_target(db, device_id, device_uid, ip)
    row = _locked(db, device_uid)
    if row is not None:
        if row.outcome == "running" and now - row.attempt_started_at < STALE_AFTER:
            return None
        if now < row.attempt_started_at or now - row.attempt_started_at < timedelta(seconds=interval_seconds):
            return None
        row.attempt_uid = uuid4()
        row.expected_ip = ip
        row.attempt_started_at = now
        row.attempt_finished_at = None
        row.outcome = "running"
        row.error_code = None
        # Do not publish a previous observation for a different IP.
        if row.observation_ip != ip:
            row.observation_ip = None
            row.observed_started_at = row.observed_finished_at = None
            row.projection = None
    else:
        row = VlanInventoryRecord(device_uid=device_uid, attempt_uid=uuid4(),
            expected_ip=ip, attempt_started_at=now, outcome="running")
        db.add(row)
    db.flush()
    return row.attempt_uid


def finish_error(db, *, device_uid, attempt_uid, now, code):
    _aware(now)
    if code not in ERROR_CODES:
        raise ValueError("Invalid VLAN collection error")
    row = _locked(db, device_uid)
    if row is None or row.attempt_uid != attempt_uid or row.outcome != "running":
        return False
    if now < row.attempt_started_at:
        raise ValueError("Invalid VLAN attempt time")
    row.outcome = "error"
    row.error_code = code
    row.attempt_finished_at = now
    db.flush()
    return True


def save_observation(db, *, device_id, device_uid, expected_ip, attempt_uid,
                     observation: VlanObservation):
    ip = str(IPv4Address(expected_ip))
    lock_target(db, device_id, device_uid, ip)
    row = _locked(db, device_uid)
    _aware(observation.started_at)
    _aware(observation.finished_at)
    if (row is None or row.attempt_uid != attempt_uid or row.outcome != "running"
            or row.expected_ip != ip):
        return False
    if (observation.started_at < row.attempt_started_at
            or observation.finished_at < observation.started_at
            or observation.finished_at - row.attempt_started_at >= STALE_AFTER
            or observation.projection.get("schema_version") != SCHEMA_VERSION):
        raise ValueError("Invalid VLAN observation")
    row.observation_ip = ip
    row.observed_started_at = observation.started_at
    row.observed_finished_at = observation.finished_at
    row.projection = observation.projection
    row.attempt_finished_at = observation.finished_at
    row.outcome = "success"
    row.error_code = None
    db.flush()
    return True
