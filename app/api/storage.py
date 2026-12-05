"""Storage visibility only. No HTTP endpoint can execute a deletion."""
from dataclasses import asdict
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Response, Query
from sqlalchemy import select, func, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import SessionLocal
from app.models.retention import RetentionRun
from app.services.retention_policy import Dataset, DEFAULTS, SUPPORTED_APPLY
from app.services.retention_engine import effective_policy, preview, MAX_RUNS, _limits
from app.services.retention_scheduler import retention_scheduler

router = APIRouter(prefix="/api/storage", tags=["Storage Management"])

# Fixed relation allowlist, including dependent history tables. Never accept
# a relation name from an HTTP caller or expose arbitrary database metadata.
RELATIONS = (
    "health_checks", "service_checks", "interface_samples", "collection_runs",
    "incidents", "service_incidents", "port_incidents", "port_notifications",
    "configuration_archives", "configuration_backup_attempts",
    "configuration_diffs", "configuration_drift_notifications",
    "maintenance_windows", "maintenance_targets", "maintenance_suppressions",
    "retention_runs",
)
EXCLUDED = (
    "inventory", "network_profiles", "alert_rules", "current_topology",
    "current_vlan_inventory", "security_audit", "scan_history", "ip_conflicts",
    "maintenance_suppressions",
)


def _error(status, detail):
    return HTTPException(status, detail, headers={"Cache-Control": "no-store"})


def _protect(response):
    response.headers["Cache-Control"] = "no-store"
    if not settings.api_auth_enabled:
        raise _error(403, "Storage management requires API authentication")


def _policy():
    try:
        return effective_policy()
    except ValueError:
        raise _error(503, "retention_configuration_unavailable") from None


def _read_only(db):
    db.execute(text("SET TRANSACTION READ ONLY"))
    _limits(db)


@router.get("/policy")
def policy(response: Response):
    _protect(response)
    current = _policy()
    configured = {item.dataset: item for item in current.datasets}
    return {
        "enabled": current.enabled,
        "mode": current.mode,
        "interval_seconds": current.interval_seconds,
        "batch_size": current.batch_size,
        "configuration_source": "environment",
        "http_deletion_supported": False,
        "datasets": [
            {
                "dataset": name,
                "configured": name in configured,
                "enabled": current.enabled and name in configured,
                "retention_days": configured[name].retention_days if name in configured else None,
                "keep_latest": configured[name].keep_latest if name in configured else None,
                "minimum_retention_days": defaults[0],
                "minimum_keep_latest": defaults[1],
                "apply_supported": name in SUPPORTED_APPLY,
            }
            for name, defaults in DEFAULTS.items()
        ],
        "excluded": list(EXCLUDED),
        "audit_capacity": MAX_RUNS,
    }


@router.get("/status")
def status(response: Response):
    _protect(response)
    return retention_scheduler.status()


@router.get("/summary")
def summary(response: Response):
    _protect(response)
    try:
        with SessionLocal.begin() as db:
            _read_only(db)
            rows = db.execute(text("""
                SELECT c.relname AS relation,
                       pg_total_relation_size(c.oid) AS total_bytes,
                       pg_relation_size(c.oid) AS heap_bytes,
                       pg_indexes_size(c.oid) AS index_bytes,
                       CASE WHEN c.reltuples < 0 THEN NULL
                            ELSE c.reltuples::bigint END AS estimated_rows
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = current_schema()
                  AND c.relkind = 'r'
                  AND c.relname = ANY(CAST(:relations AS text[]))
                ORDER BY c.relname
            """), {"relations": list(RELATIONS)}).mappings().all()
            history_count = db.scalar(select(func.count()).select_from(RetentionRun)) or 0
            result = [dict(row) for row in rows]
        return {
            "observed_at": datetime.now(timezone.utc),
            "scope": "tracked_history_relations",
            "total_bytes": sum(row["total_bytes"] for row in result),
            "relations": result,
            "missing_relations": sorted(set(RELATIONS) - {row["relation"] for row in result}),
            "estimated_row_counts": True,
            "audit_count": history_count,
            "audit_capacity": MAX_RUNS,
            "disk_reclamation_guaranteed": False,
        }
    except SQLAlchemyError:
        raise _error(503, "storage_summary_unavailable") from None


@router.get("/preview/{dataset}")
def preview_dataset(dataset: Dataset, response: Response):
    _protect(response)
    current = _policy()
    if not current.enabled or not any(p.dataset == dataset for p in current.datasets):
        raise _error(409, "retention_dataset_not_enabled")
    result = preview(dataset, policy=current)
    if result.outcome != "success":
        raise _error(503, "retention_preview_unavailable")
    return {
        **asdict(result),
        "batch_size": current.batch_size,
        "apply_supported": dataset in SUPPORTED_APPLY,
        "advisory_only": True,
    }


@router.get("/runs")
def runs(response: Response, dataset: Dataset | None = None,
         limit: int = Query(20, ge=1, le=100),
         offset: int = Query(0, ge=0, le=100000)):
    _protect(response)
    try:
        with SessionLocal.begin() as db:
            _read_only(db)
            stmt = select(RetentionRun)
            if dataset is not None:
                stmt = stmt.where(RetentionRun.dataset == dataset)
            total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
            rows = list(db.scalars(stmt.order_by(RetentionRun.finished_at.desc(),
                RetentionRun.run_uid.desc()).offset(offset).limit(limit)))
            fields = ("run_uid", "dataset", "cutoff_at", "started_at", "finished_at",
                      "batch_size", "deleted_count", "outcome", "error_code")
            history = [{field: getattr(row, field) for field in fields} for row in rows]
        return {"total": total, "limit": limit, "offset": offset, "runs": history}
    except SQLAlchemyError:
        raise _error(503, "retention_history_unavailable") from None
