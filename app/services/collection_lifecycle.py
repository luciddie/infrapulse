"""Lifecycle for the independent, opt-in collection engine."""
import logging
from threading import Lock, Thread
from app.metrics import COLLECTION_ENABLED, COLLECTION_LEADER, COLLECTION_TARGETS
from app.config import settings

from app.services.collection_leadership import collection_leadership
from app.services.collection_profiles import load_profiles
from app.services.collection_scheduler import CollectionEngine
from app.services.port_alert_evaluator import evaluate_port_alerts
from app.services.port_notification_outbox import deliver_pending
from app.services.backup_profiles import load_backup_profiles, resolve_backup_profiles
from app.services.backup_scheduler import BackupScheduler
from app.services.vlan_profiles import load_vlan_profiles, resolve_vlan_profiles
from app.services.vlan_scheduler import VlanScheduler
from app.services.configuration_drift import DriftScheduler
from app.services.drift_notification_outbox import deliver_pending as deliver_drift_pending
from time import monotonic

logger = logging.getLogger("infrapulse.collection")


class CollectionScheduler:
    def __init__(self, *, leadership=collection_leadership):
        self._leadership = leadership
        self._lock = Lock()
        self.thread = None
        self.engine = None
        self._leader = False
        self._status_lock = Lock()

    def start(self, raw_profiles: str, *, environ=None):
        with self._lock:
            if self.thread is not None and self.thread.is_alive():
                return
            # Validate everything before starting a thread or contacting devices.
            engine = CollectionEngine(load_profiles(raw_profiles), environ=environ)
            if engine.enabled and not settings.api_auth_enabled:
                raise ValueError("Collection scheduler requires API authentication")
            if engine.enabled and not settings.network_policy_enabled:
                raise ValueError("Collection scheduler requires network policy")
            backup_profiles = load_backup_profiles(settings.backup_profiles_json.get_secret_value())
            if backup_profiles.enabled and not engine.enabled:
                raise ValueError("Backup scheduler requires enabled collection scheduler")
            targets, keyring = resolve_backup_profiles(
                backup_profiles, settings.backup_keyring_json.get_secret_value()
                if settings.backup_keyring_json else None, environ=environ)
            if settings.configuration_drift_enabled and not backup_profiles.enabled:
                raise ValueError("Configuration drift requires enabled backup scheduler")
            backup = BackupScheduler(targets, keyring)
            drift = DriftScheduler(targets, keyring) if settings.configuration_drift_enabled else DriftScheduler()
            vlan_profiles = load_vlan_profiles(settings.vlan_profiles_json.get_secret_value())
            if vlan_profiles.enabled and not engine.enabled:
                raise ValueError("VLAN inventory requires enabled collection scheduler")
            vlan = VlanScheduler(resolve_vlan_profiles(vlan_profiles, environ=environ))
            self.engine = engine
            COLLECTION_ENABLED.set(int(engine.enabled))
            COLLECTION_TARGETS.set(len(engine.status()))
            self._set_leader(False)
            if not engine.enabled:
                return
            self.thread = Thread(target=self._loop, args=(engine, backup, drift, vlan),
                                 name="infrapulse-collection", daemon=True)
            self.thread.start()

    def _set_leader(self, value):
        with self._status_lock:
            self._leader = value
            COLLECTION_LEADER.set(int(value))

    def status(self):
        with self._lock:
            engine = self.engine
            running = bool(self.thread and self.thread.is_alive())
            with self._status_lock:
                leader = self._leader
            return {
                "enabled": bool(engine and engine.enabled),
                "running": running,
                "leader_last_observed": leader and running,
                "scope": "local_process",
                "targets": engine.status() if engine else [],
            }

    def _loop(self, engine, backup, drift, vlan):
        stop = engine.stop_event
        while not stop.is_set():
            try:
                with self._leadership() as owns:
                    if owns is not None:
                        def probe():
                            held = owns()
                            self._set_leader(held)
                            return held
                        next_alert_evaluation = 0.0
                        next_drift_delivery = 0.0
                        while not stop.is_set() and probe():
                            engine.run_due(can_dispatch=probe)
                            if not probe():
                                break
                            if settings.port_alerts_enabled and monotonic() >= next_alert_evaluation:
                                try:
                                    evaluate_port_alerts(can_dispatch=probe, stop_event=stop)
                                except Exception:
                                    logger.warning("Port alert evaluation unavailable")
                                try:
                                    deliver_pending(can_dispatch=probe, stop_event=stop)
                                except Exception:
                                    logger.warning("Port notification delivery unavailable")
                                next_alert_evaluation = monotonic() + 30
                            try:
                                backup.run_due(can_dispatch=probe, stop_event=stop)
                            except Exception:
                                logger.warning("Configuration backup unavailable")
                            try:
                                drift.run_due(can_dispatch=probe, stop_event=stop)
                            except Exception:
                                logger.warning("Configuration drift evaluation unavailable")
                            if monotonic() >= next_drift_delivery:
                                try:
                                    deliver_drift_pending(can_dispatch=probe, stop_event=stop)
                                except Exception:
                                    logger.warning("Configuration drift notification delivery unavailable")
                                next_drift_delivery = monotonic() + 30
                            try:
                                vlan.run_due(can_dispatch=probe, stop_event=stop)
                            except Exception:
                                logger.warning("VLAN inventory collection unavailable")
                            delay = engine.seconds_until_due()
                            if stop.wait(min(5.0, max(0.1, delay if delay is not None else 5.0))):
                                break
            except Exception:
                logger.warning("Collection leadership unavailable; dispatch suspended")
            finally:
                self._set_leader(False)
            stop.wait(5)

    def stop(self):
        with self._lock:
            if self.engine is not None:
                self.engine.stop_event.set()
            if self.thread is not None:
                self.thread.join()
                self.thread = None
            self._set_leader(False)
            COLLECTION_ENABLED.set(0)
            COLLECTION_TARGETS.set(0)


collection_scheduler = CollectionScheduler()
