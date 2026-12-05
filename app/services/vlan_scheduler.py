"""Sequential VLAN collection, durable reservations and safe publication."""
import asyncio
import logging
from datetime import datetime, timezone
from time import monotonic

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.device import Device
from app.repositories.vlan_inventory import reserve_attempt, finish_error, save_observation, ERROR_CODES
from app.security import NetworkPolicyError
from app.services.routeros.client import RouterOsFailure
from app.services.routeros.vlan_inventory import collect_vlan_inventory
from app.services.vlan_intelligence import analyze_inventory
from app.services.snmp.service import _guard, _active

logger = logging.getLogger("infrapulse.vlan")


def _limits(db):
    db.execute(text("SET LOCAL statement_timeout = 3000"))
    db.execute(text("SET LOCAL lock_timeout = 1000"))


def run_vlan(profile, config, *, can_dispatch=lambda: True, capture=collect_vlan_inventory):
    if not can_dispatch():
        return "interrupted"
    ip = str(profile.expected_ip)
    attempt = None
    device_id = None
    claimed = False
    code = "storage"
    try:
        config.authorize_target(ip)
        with SessionLocal.begin() as db:
            _limits(db)
            device_id = db.scalar(select(Device.id).where(
                Device.device_uid == profile.device_uid, Device.ip_address == ip))
        if device_id is None:
            return "identity_changed"
        with _guard:
            if _active:
                return "busy"
            _active.add(device_id)
            claimed = True
        if not can_dispatch():
            return "interrupted"
        with SessionLocal.begin() as db:
            _limits(db)
            attempt = reserve_attempt(db, device_id=device_id, device_uid=profile.device_uid,
                expected_ip=ip, now=datetime.now(timezone.utc), interval_seconds=profile.interval_seconds)
        if attempt is None:
            return "not_due"
        if not can_dispatch():
            raise RouterOsFailure("interrupted")
        observation = asyncio.run(capture(config, ip))
        # Verify diagnostic expansion bounds before publishing the projection.
        analyze_inventory(observation.projection)
        if not can_dispatch():
            raise RouterOsFailure("interrupted")
        config.authorize_target(ip)
        with SessionLocal.begin() as db:
            _limits(db)
            saved = save_observation(db, device_id=device_id, device_uid=profile.device_uid,
                expected_ip=ip, attempt_uid=attempt, observation=observation)
            if not saved or not can_dispatch():
                raise RouterOsFailure("interrupted")
        return "success"
    except RouterOsFailure as exc:
        code = str(exc) if str(exc) in ERROR_CODES else "transport"
    except NetworkPolicyError:
        code = "denied"
    except ValueError:
        code = "identity_changed"
    except Exception:
        code = "storage"
    finally:
        if claimed:
            with _guard:
                _active.discard(device_id)
    if attempt is not None:
        try:
            with SessionLocal.begin() as db:
                _limits(db)
                finish_error(db, device_uid=profile.device_uid, attempt_uid=attempt,
                             now=datetime.now(timezone.utc), code=code)
        except Exception:
            logger.warning("VLAN attempt finalization unavailable")
    return code


class VlanScheduler:
    """One target per 60 seconds globally, fixed delay and fair rotation."""
    def __init__(self, targets=(), *, clock=monotonic, runner=run_vlan):
        self._targets = tuple(targets)
        self._clock = clock
        self._runner = runner
        self._index = 0
        self._due = 0.0

    def run_due(self, *, can_dispatch=lambda: True, stop_event=None):
        def permitted():
            return (stop_event is None or not stop_event.is_set()) and can_dispatch()
        if not self._targets or self._clock() < self._due or not permitted():
            return None
        profile, config = self._targets[self._index]
        self._index = (self._index + 1) % len(self._targets)
        try:
            return self._runner(profile, config, can_dispatch=permitted)
        finally:
            self._due = self._clock() + 60
