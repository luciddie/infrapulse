"""Retention execution with bounded batches and transactional audit.

Destructive paths are deliberately limited to simple history tables.
Complex dependencies remain preview-only until writer coordination is proven.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import delete, select, func, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import SessionLocal
from app.models.health_check import HealthCheck
from app.models.service_check import ServiceCheck
from app.models.topology import CollectionRun
from app.models.incident import Incident
from app.models.service_incident import ServiceIncident
from app.models.retention import RetentionRun
from app.repositories.retention_monitoring import monitoring_candidates, MONITORING_DATASETS
from app.repositories.retention_incidents import incident_candidates, INCIDENT_DATASETS
from app.repositories.retention_archives import archive_candidates, attempt_candidates
from app.repositories.retention_maintenance import maintenance_candidates
from app.repositories.retention_diagnostics import diagnostic_candidates
from app.services.retention_policy import load_retention_policy, SUPPORTED_APPLY

MAX_RUNS = 100000
# Fixed table lock order (not caller-controlled). SHARE ROW EXCLUSIVE blocks
# concurrent inserts, updates and deletes while permitting ordinary reads.
# Short timeouts make contention fail closed rather than delay monitoring.
# Apply only to simple histories, never archive/outbox/maintenance dependencies.
SIMPLE = {
    "health_checks": (HealthCheck, ("devices", "health_checks", "incidents")),
    "service_checks": (ServiceCheck, ("devices", "services", "incidents", "service_checks", "service_incidents")),
    "collection_runs": (CollectionRun, ("devices", "collection_runs", "incidents")),
    "device_incidents": (Incident, ("devices", "incidents")),
    "service_incidents": (ServiceIncident, ("devices", "services", "service_incidents")),
}


@dataclass(frozen=True)
class Result:
    dataset: str
    mode: str
    outcome: str
    cutoff_at: datetime
    candidate_count: int = 0
    deleted_count: int = 0
    batch_limit_reached: bool = False
    error_code: str | None = None


def candidate_statement(policy, *, now, batch_size):
    args = dict(now=now, batch_size=batch_size)
    if policy.dataset in MONITORING_DATASETS:
        return monitoring_candidates(policy, **args)
    if policy.dataset in INCIDENT_DATASETS:
        return incident_candidates(policy, **args)
    if policy.dataset == "configuration_archives":
        return archive_candidates(policy, **args)
    if policy.dataset == "backup_attempts":
        return attempt_candidates(policy, **args)
    if policy.dataset == "maintenance_history":
        return maintenance_candidates(policy, **args)
    if policy.dataset == "diagnostic_runs":
        return diagnostic_candidates(policy, **args)
    raise ValueError("Unsupported dataset")


def effective_policy():
    return load_retention_policy(settings.retention_policy_json.get_secret_value(),
                                 api_auth_enabled=settings.api_auth_enabled)


def _limits(db):
    db.execute(text("SET LOCAL statement_timeout = 3000"))
    db.execute(text("SET LOCAL lock_timeout = 500"))


def preview(dataset, *, policy=None):
    """Read-only transaction, no audit writes, no identifiers returned."""
    policy = effective_policy() if policy is None else policy
    item = next((p for p in policy.datasets if p.dataset == dataset), None)
    if not settings.api_auth_enabled or not policy.enabled or item is None:
        raise ValueError("Retention dataset not enabled")
    now = datetime.now(timezone.utc)
    try:
        with SessionLocal.begin() as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            _limits(db)
            rows = db.execute(candidate_statement(item, now=now,
                              batch_size=policy.batch_size)).all()
        return Result(dataset, "dry_run", "success", item.cutoff(now),
                      candidate_count=len(rows),
                      batch_limit_reached=len(rows) == policy.batch_size)
    except SQLAlchemyError:
        return Result(dataset, "dry_run", "error", item.cutoff(now),
                      error_code="storage")


class RetentionError(RuntimeError):
    pass


def _apply_one(dataset, *, can_dispatch=lambda: True):
    """Internal scheduler entrypoint; reload deployment policy, never trust preview."""
    policy = effective_policy()
    item = next((p for p in policy.datasets if p.dataset == dataset), None)
    if (not settings.api_auth_enabled or not policy.enabled
            or policy.mode != "apply" or not policy.confirm_irreversible_deletion
            or item is None or dataset not in SUPPORTED_APPLY or dataset not in SIMPLE):
        raise RetentionError("unsupported")
    model, tables = SIMPLE[dataset]
    now = datetime.now(timezone.utc)
    count = 0
    try:
        with SessionLocal.begin() as db:
            _limits(db)
            if not can_dispatch():
                raise RetentionError("interrupted")
            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(1229997650, 173)")):
                raise RetentionError("lock_conflict")
            if (db.scalar(select(func.count()).select_from(RetentionRun)) or 0) >= MAX_RUNS:
                raise RetentionError("capacity")
            # Deliberately coarse locks for the initial supported datasets.
            # NOWAIT prevents waiting behind active writers; a failed lock
            # aborts the transaction. Fixed allowlist only, no input SQL.
            for table in tables:
                db.execute(text("LOCK TABLE " + table + " IN SHARE ROW EXCLUSIVE MODE NOWAIT"))
            now = datetime.now(timezone.utc)
            rows = db.execute(candidate_statement(item, now=now,
                              batch_size=policy.batch_size)).all()
            ids = [row[0] for row in rows]
            if not can_dispatch():
                raise RetentionError("interrupted")
            if ids:
                count = len(db.execute(delete(model).where(model.id.in_(ids))
                            .returning(model.id)).all())
                if count != len(ids):
                    raise RetentionError("storage")
            db.add(RetentionRun(run_uid=uuid4(), dataset=dataset,
                cutoff_at=item.cutoff(now), started_at=now,
                finished_at=datetime.now(timezone.utc), batch_size=policy.batch_size,
                deleted_count=count, outcome="success", error_code=None))
            db.flush()
        return Result(dataset, "apply", "success", item.cutoff(now), count, count,
                      count == policy.batch_size)
    except (SQLAlchemyError, RetentionError) as exc:
        # No success is reported on rollback or uncertain commit outcome.
        # Avoid writing misleading failure rows after an ambiguous commit.
        code = str(exc) if isinstance(exc, RetentionError) else "storage"
        return Result(dataset, "apply", "error", item.cutoff(now), error_code=code)
