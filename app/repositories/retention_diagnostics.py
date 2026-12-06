"""Read-only diagnostic history retention candidates."""
from sqlalchemy import select, tuple_
from sqlalchemy.orm import aliased

from app.models.diagnostic_run import DiagnosticRun
from app.services.retention_policy import MAX_BATCH


def diagnostic_candidates(policy, *, now, batch_size):
    if policy.dataset != "diagnostic_runs" or type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH:
        raise ValueError("Invalid diagnostic retention selection")
    model = DiagnosticRun
    stmt = select(model.run_uid, model.device_uid).where(
        model.created_at < policy.cutoff(now))
    if policy.keep_latest:
        newer = aliased(model)
        protected_floor = select(newer.run_uid).where(
            newer.device_uid == model.device_uid,
            newer.kind == model.kind,
            newer.created_at <= now,
            tuple_(newer.created_at, newer.run_uid) >
            tuple_(model.created_at, model.run_uid)
        ).order_by(newer.created_at.desc(), newer.run_uid.desc()).offset(
            policy.keep_latest - 1).limit(1).correlate(model).exists()
        stmt = stmt.where(protected_floor)
    return stmt.order_by(model.created_at, model.run_uid).limit(batch_size)
