"""Bounded sequential collection engine; lifecycle/leadership wired separately."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Event, Lock
from time import monotonic
from typing import Callable

from sqlalchemy import select

from app.database import SessionLocal
from app.models.device import Device
from app.metrics import record_collection_attempt
from app.security import NetworkPolicyError
from app.services.collection_profiles import CollectionProfile, CollectionProfiles, resolve_profiles
from app.services.snmp.config import SnmpConfig
from app.services.snmp.service import CollectionBusy, discover_device
from app.services.routeros.config import RouterOsConfig
from app.services.routeros.service import discover_router


class TargetChanged(ValueError):
    pass


def dispatch(profile: CollectionProfile, config: SnmpConfig | RouterOsConfig) -> str:
    """Resolve an explicit inventory target; the collector rechecks identity."""
    expected = (profile.device_uid, str(profile.expected_ip))
    config.authorize_target(expected[1])
    with SessionLocal() as db:
        device_id = db.scalar(select(Device.id).where(
            Device.device_uid == expected[0], Device.ip_address == expected[1]))
    if device_id is None:
        raise TargetChanged("Collection target changed")
    if profile.collector == "snmp" and isinstance(config, SnmpConfig):
        return discover_device(device_id, config, include_counters=profile.include_counters,
                               expected_identity=expected).result.outcome
    if profile.collector == "routeros" and isinstance(config, RouterOsConfig):
        return discover_router(device_id, config, include_counters=profile.include_counters,
                               expected_identity=expected).snapshot.outcome
    raise ValueError("Collector configuration mismatch")


@dataclass
class ScheduledTarget:
    profile: CollectionProfile
    config: SnmpConfig | RouterOsConfig = field(repr=False)
    due: float = 0.0
    last_outcome: str = "pending"
    last_attempt: datetime | None = None
    last_success: datetime | None = None


class CollectionEngine:
    """One due target at a time; fixed delay after completion, no catch-up."""

    def __init__(self, profiles: CollectionProfiles, *, environ=None,
                 clock: Callable[[], float] = monotonic,
                 runner: Callable = dispatch):
        self._clock = clock
        self._runner = runner
        self._cycle = Lock()
        self._state = Lock()
        self.stop_event = Event()
        self.enabled = profiles.enabled
        resolved = resolve_profiles(profiles, environ)
        now = clock()
        self._targets = [ScheduledTarget(p, c, due=now) for p, c in resolved]

    def run_due(self, *, can_dispatch: Callable[[], bool] = lambda: True) -> int:
        if not self.enabled or self.stop_event.is_set() or not self._cycle.acquire(blocking=False):
            return 0
        attempts = 0
        try:
            with self._state:
                due = sorted((t for t in self._targets if t.due <= self._clock()),
                             key=lambda t: t.due)
            for target in due:
                if self.stop_event.is_set() or not can_dispatch():
                    break
                with self._state:
                    target.last_attempt = datetime.now(timezone.utc)
                    target.last_outcome = "running"
                started = monotonic()
                try:
                    outcome = self._runner(target.profile, target.config)
                    if outcome not in ("success", "partial", "error"):
                        outcome = "error"
                except CollectionBusy:
                    outcome = "busy"
                except NetworkPolicyError:
                    outcome = "denied"
                except TargetChanged:
                    outcome = "identity_changed"
                except Exception:
                    # No exception text or credential-bearing traceback in status.
                    outcome = "error"
                with self._state:
                    target.last_outcome = outcome
                    if outcome == "success":
                        target.last_success = datetime.now(timezone.utc)
                    target.due = self._clock() + target.profile.interval_seconds
                record_collection_attempt(target.profile.collector, outcome, max(0.0, monotonic() - started))
                attempts += 1
            return attempts
        finally:
            self._cycle.release()

    def seconds_until_due(self) -> float | None:
        with self._state:
            if not self._targets:
                return None
            return max(0.0, min(t.due for t in self._targets) - self._clock())

    def status(self) -> list[dict]:
        with self._state:
            now = self._clock()
            return [{
                "device_uid": str(t.profile.device_uid),
                "expected_ip": str(t.profile.expected_ip),
                "collector": t.profile.collector,
                "interval_seconds": t.profile.interval_seconds,
                "last_outcome": t.last_outcome,
                "last_attempt": t.last_attempt,
                "last_success": t.last_success,
                "due_in_seconds": None if t.last_outcome == "running" else max(0, t.due - now),
            } for t in self._targets]
