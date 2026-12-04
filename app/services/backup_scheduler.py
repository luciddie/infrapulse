"""Sequential configuration capture under collection leadership."""
import asyncio
import logging
from datetime import datetime, timezone
from time import monotonic
from uuid import uuid4

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.device import Device
from app.repositories.configuration_backups import (
    reserve_attempt, finish_error, save_archive, BackupStorageError, ERROR_CODES,
)
from app.security import NetworkPolicyError
from app.services.backup_crypto import ArchiveMetadata, ArchiveCryptoError
from app.services.routeros.client import RouterOsFailure
from app.services.routeros.configuration_snapshot import capture_configuration, SCHEMA_VERSION
from app.services.snmp.service import _guard, _active

logger = logging.getLogger("infrapulse.backup")


def _limits(db):
    db.execute(text("SET LOCAL statement_timeout = 3000"))
    db.execute(text("SET LOCAL lock_timeout = 1000"))


def run_backup(profile, config, keyring, *, can_dispatch=lambda: True, capture=capture_configuration):
    """No database transaction during network capture; no plaintext in logs."""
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
            raise BackupStorageError("interrupted")
        snapshot = asyncio.run(capture(config, ip))
        if not can_dispatch():
            raise BackupStorageError("interrupted")
        config.authorize_target(ip)
        metadata = ArchiveMetadata(uuid4(), profile.device_uid, profile.expected_ip,
            SCHEMA_VERSION, snapshot.started_at, snapshot.finished_at, keyring.active_key_id)
        with SessionLocal.begin() as db:
            _limits(db)
            save_archive(db, attempt_id=attempt, device_id=device_id, metadata=metadata,
                         payload=snapshot.payload, keyring=keyring)
        return "success"
    except RouterOsFailure as exc:
        code = str(exc) if str(exc) in ERROR_CODES else "transport"
    except NetworkPolicyError:
        code = "denied"
    except ArchiveCryptoError:
        code = "crypto"
    except BackupStorageError as exc:
        code = str(exc) if str(exc) in ERROR_CODES else "storage"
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
                finish_error(db, attempt, now=datetime.now(timezone.utc), code=code)
        except Exception:
            logger.warning("Backup attempt finalization unavailable")
    return code


class BackupScheduler:
    """Check durable due state at most once per minute per target.

    Dispatch at most one network capture per cycle, rotating targets fairly.
    """
    def __init__(self, targets=(), keyring=None, *, clock=monotonic, runner=run_backup):
        self._targets = tuple(targets)
        self._keyring = keyring
        self._clock = clock
        self._runner = runner
        self._index = 0
        self._due = 0.0

    def run_due(self, *, can_dispatch=lambda: True, stop_event=None):
        if not self._targets or self._clock() < self._due:
            return None
        if (stop_event is not None and stop_event.is_set()) or not can_dispatch():
            return None
        profile, config = self._targets[self._index]
        self._index = (self._index + 1) % len(self._targets)
        try:
            return self._runner(profile, config, self._keyring, can_dispatch=lambda:
                (stop_event is None or not stop_event.is_set()) and can_dispatch())
        finally:
            self._due = self._clock() + 60
