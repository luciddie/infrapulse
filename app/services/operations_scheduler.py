"""Leader-locked background scheduler for due report schedules and integration collections."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import threading

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.database import SessionLocal, engine
from app.integrations.sdk import IntegrationError, get_connector
from app.models.integration_sdk import IntegrationCollectionRun, IntegrationConnection
from app.models.report_schedule import ReportRun, ReportSchedule
from app.security import NetworkPolicyError, enforce_network_policy
from app.services.credentials import decrypt_credentials
from app.services.integration_mock import collect_mock_observations
from app.services.mikrotik_correlation import correlate_mikrotik_observations
from app.services.notification_engine import claim_and_process_outbox_batch
from app.services.reports import compute_next_run, generate_scheduled_report
from app.services.switch_correlation import correlate_switch_observations

logger = logging.getLogger("infrapulse.operations_scheduler")

OPERATIONS_SCHEDULER_LOCK_ID = 918274001


def run_due_report_schedules_once(db: Session, *, now: datetime | None = None) -> list[int]:
    """Execute all enabled report schedules whose next_run_at is due."""
    current = now or datetime.now(timezone.utc)
    due = list(
        db.scalars(
            select(ReportSchedule).where(
                ReportSchedule.enabled.is_(True),
                or_(ReportSchedule.next_run_at.is_(None), ReportSchedule.next_run_at <= current),
            ).with_for_update(skip_locked=True)
        )
    )
    executed_ids: list[int] = []
    for sched in due:
        try:
            with db.begin_nested():
                generate_scheduled_report(db, sched, current)
            executed_ids.append(sched.id)
        except Exception as exc:
            sched.next_run_at = compute_next_run(sched.cadence, current)
            db.add(
                ReportRun(
                    schedule_id=sched.id,
                    report_type=sched.report_type,
                    export_format=sched.export_format,
                    status="failed",
                    row_count=0,
                    error=str(exc)[:255],
                    generated_at=current,
                )
            )
    if due:
        db.commit()
    return executed_ids


def run_due_notification_outbox_once(
    db: Session,
    *,
    batch_size: int = 20,
    allow_private_targets: bool = False,
) -> dict[str, int]:
    """Process due NotificationOutbox items in background leader tick."""
    summary = claim_and_process_outbox_batch(
        db,
        worker_id="operations-scheduler",
        batch_size=batch_size,
        allow_private_targets=allow_private_targets,
    )
    if summary.get("claimed", 0) > 0:
        db.commit()
    return summary


def run_due_integration_schedules_once(db: Session, *, now: datetime | None = None) -> list[int]:
    """Execute all enabled integration connections with a due schedule_interval_seconds."""
    current = now or datetime.now(timezone.utc)
    due = list(
        db.scalars(
            select(IntegrationConnection).where(
                IntegrationConnection.enabled.is_(True),
                IntegrationConnection.schedule_interval_seconds.is_not(None),
                or_(
                    IntegrationConnection.next_run_at.is_(None),
                    IntegrationConnection.next_run_at <= current,
                ),
            )
        )
    )
    executed_ids: list[int] = []
    for conn in due:
        interval = conn.schedule_interval_seconds or 300
        if conn.mock_mode:
            obs_dicts = [o.to_dict() for o in collect_mock_observations(conn.vendor, conn.host)]
            db.add(
                IntegrationCollectionRun(
                    connection_id=conn.id,
                    status="completed",
                    observations_count=len(obs_dicts),
                    observations_json=obs_dicts[:2000],
                    started_at=current,
                    completed_at=datetime.now(timezone.utc),
                )
            )
            conn.last_collected_at = current
            conn.last_error = None
        else:
            try:
                enforce_network_policy(conn.host)
            except NetworkPolicyError:
                conn.last_error = "Target outside allowed networks"
                conn.next_run_at = current + timedelta(seconds=interval)
                db.add(
                    IntegrationCollectionRun(
                        connection_id=conn.id,
                        status="failed",
                        observations_count=0,
                        observations_json=[],
                        structured_error=IntegrationError(
                            code="network_policy_denied", message=conn.last_error
                        ).to_dict(),
                        started_at=current,
                        completed_at=current,
                    )
                )
                continue
            connector = get_connector(conn.vendor)
            creds = decrypt_credentials(conn.credentials_encrypted)
            res = connector.collect_readonly(
                host=conn.host,
                config=conn.config_json or {},
                credentials=creds,
                agent_id=None,
            )
            obs_dicts = [o.to_dict() for o in res.observations]
            if res.ok:
                if conn.vendor == "mikrotik":
                    correlate_mikrotik_observations(db, obs_dicts, source_host=conn.host)
                elif conn.vendor in {"origo", "snmp", "lldp", "fdb"}:
                    correlate_switch_observations(db, obs_dicts, source_vendor=conn.vendor, source_host=conn.host)
                conn.last_collected_at = current
                conn.last_error = None
            else:
                conn.last_error = res.error.message if res.error else "Scheduled collection failed"
            db.add(
                IntegrationCollectionRun(
                    connection_id=conn.id,
                    status="completed" if res.ok else "failed",
                    observations_count=len(obs_dicts),
                    observations_json=obs_dicts[:2000],
                    structured_error=res.error.to_dict() if res.error else None,
                    started_at=current,
                    completed_at=datetime.now(timezone.utc),
                )
            )
        conn.next_run_at = current + timedelta(seconds=interval)
        executed_ids.append(conn.id)
    if due:
        db.commit()
    return executed_ids


def run_due_notification_outbox_once(
    db: Session,
    *,
    batch_size: int = 20,
    allow_private_targets: bool = False,
) -> dict[str, int]:
    """Process due NotificationOutbox items in background leader tick."""
    summary = claim_and_process_outbox_batch(
        db,
        worker_id="operations-scheduler",
        batch_size=batch_size,
        allow_private_targets=allow_private_targets,
    )
    if summary.get("claimed", 0) > 0:
        db.commit()
    return summary


class OperationsScheduler:
    """Periodic leader-locked background runner for report & integration schedules."""

    def __init__(self, tick_seconds: int = 30) -> None:
        self.tick_seconds = tick_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="operations-scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick_once()
            except Exception:
                logger.exception("event=operations_scheduler_tick_error")
            self._stop_event.wait(self.tick_seconds)

    def tick_once(self) -> None:
        with engine.connect() as lock_conn:
            acquired = bool(
                lock_conn.execute(
                    text("SELECT pg_try_advisory_lock(:lock_id)"),
                    {"lock_id": OPERATIONS_SCHEDULER_LOCK_ID},
                ).scalar()
            )
            if not acquired:
                return
            try:
                with SessionLocal() as db:
                    run_due_report_schedules_once(db)
                    run_due_integration_schedules_once(db)
                    try:
                        run_due_notification_outbox_once(db)
                    except Exception:
                        logger.exception("event=operations_scheduler_outbox_error")
            finally:
                lock_conn.execute(
                    text("SELECT pg_advisory_unlock(:lock_id)"),
                    {"lock_id": OPERATIONS_SCHEDULER_LOCK_ID},
                )


operations_scheduler = OperationsScheduler()
