"""Independent opt-in retention scheduler; no catch-up burst."""
import logging
from dataclasses import asdict
from threading import Event, Lock, Thread
from time import monotonic

from app.services.collection_leadership import retention_leadership
from app.services.retention_engine import effective_policy, preview, _apply_one

logger = logging.getLogger("infrapulse.retention")


class RetentionScheduler:
    def __init__(self, *, leadership=retention_leadership, clock=monotonic):
        self._leadership = leadership
        self._clock = clock
        self._lifecycle = Lock()
        self._state_lock = Lock()
        self._stop = Event()
        self.thread = None
        self._policy = None
        self._leader = False
        self._due = None
        self._cursor = 0
        self._last = None

    def start(self):
        with self._lifecycle:
            if self.thread is not None and self.thread.is_alive():
                return
            policy = effective_policy()
            self._stop = Event()
            with self._state_lock:
                self._policy = policy
                self._cursor = 0
                self._last = None
                self._leader = False
                # Wait one full interval after startup, including failover.
                self._due = self._clock() + policy.interval_seconds if policy.enabled else None
            if policy.enabled:
                self.thread = Thread(target=self._loop, name="infrapulse-retention", daemon=True)
                self.thread.start()

    def status(self):
        with self._state_lock:
            running = bool(self.thread and self.thread.is_alive())
            return {
                "scope": "local_process",
                "enabled": bool(self._policy and self._policy.enabled),
                "mode": self._policy.mode if self._policy else "dry_run",
                "running": running,
                "leader_last_observed": self._leader and running,
                "seconds_until_due": max(0, int(self._due-self._clock()))
                    if running and self._due is not None else None,
                "last_result": dict(self._last) if self._last else None,
            }

    def _set_leader(self, value):
        with self._state_lock:
            self._leader = bool(value)

    def run_due(self, *, can_dispatch):
        """One dataset per interval; use only from the elected worker."""
        policy = self._policy
        if not policy or not policy.enabled or self._stop.is_set():
            return None
        with self._state_lock:
            if self._due is None or self._clock() < self._due:
                return None
        def permitted():
            return not self._stop.is_set() and can_dispatch()
        if not permitted():
            return None
        item = policy.datasets[self._cursor]
        try:
            # Settings are deployment-managed. An unexpected runtime change
            # suspends dispatch until the scheduler is restarted.
            if effective_policy() != policy or not permitted():
                return None
            result = (preview(item.dataset, policy=policy) if policy.mode == "dry_run"
                      else _apply_one(item.dataset, can_dispatch=permitted))
            with self._state_lock:
                self._last = asdict(result)
            if result.outcome != "success":
                logger.warning("Retention batch unsuccessful")
            return result
        except Exception:
            logger.warning("Retention batch unavailable")
            with self._state_lock:
                self._last = {"dataset": item.dataset, "mode": policy.mode,
                              "outcome": "error", "error_code": "storage"}
            return None
        finally:
            with self._state_lock:
                self._cursor = (self._cursor + 1) % len(policy.datasets)
                self._due = self._clock() + policy.interval_seconds

    def _loop(self):
        while not self._stop.is_set():
            try:
                with self._leadership() as owns:
                    if owns is not None:
                        def probe():
                            held = owns()
                            self._set_leader(held)
                            return held
                        # Delay first batch after acquiring a new session.
                        with self._state_lock:
                            self._due = self._clock() + self._policy.interval_seconds
                        while not self._stop.is_set() and probe():
                            self.run_due(can_dispatch=probe)
                            if self._stop.wait(5):
                                break
            except Exception:
                logger.warning("Retention leadership unavailable")
            finally:
                self._set_leader(False)
            self._stop.wait(5)

    def stop(self):
        with self._lifecycle:
            self._stop.set()
            if self.thread is not None:
                self.thread.join()
                self.thread = None
            self._set_leader(False)


retention_scheduler = RetentionScheduler()
