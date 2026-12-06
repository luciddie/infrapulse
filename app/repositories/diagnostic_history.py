"""Bounded persistence and retrieval of explicitly saved diagnostics."""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, text, tuple_

from app.database import SessionLocal
from app.models.diagnostic_run import DiagnosticRun
from app.services.active_diagnostics import ProbeResult
from app.services.diagnostic_evidence import PassiveDiagnostics
from app.services.incident_correlation import CorrelationResult

DiagnosticKind = Literal["passive", "active", "correlation"]
DiagnosticResult = PassiveDiagnostics | ProbeResult | CorrelationResult
MAX_PAGE_SIZE = 100


class HistoryEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)
    run_uid: UUID
    device_uid: UUID
    kind: DiagnosticKind
    created_at: datetime
    observed_at: datetime
    schema_version: int
    result: dict


class HistoryPage(BaseModel):
    entries: list[HistoryEntry]
    has_more: bool


def save_result(result: DiagnosticResult) -> HistoryEntry:
    if isinstance(result, PassiveDiagnostics):
        kind = "passive"
    elif isinstance(result, ProbeResult):
        kind = "active"
    elif isinstance(result, CorrelationResult):
        kind = "correlation"
    else:
        raise ValueError("Unsupported diagnostic result")
    now = datetime.now(timezone.utc)
    if result.observed_at.utcoffset() is None or result.observed_at > now:
        raise ValueError("Invalid observation timestamp")
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        row = DiagnosticRun(run_uid=uuid4(), device_uid=result.device_uid,
                            kind=kind, created_at=now,
                            observed_at=result.observed_at, schema_version=1,
                            result=result.model_dump(mode="json"))
        db.add(row)
        db.flush()
        return HistoryEntry.model_validate(row)


def get_history_entry(device_uid: UUID, run_uid: UUID) -> HistoryEntry | None:
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        row = db.scalar(select(DiagnosticRun).where(
            DiagnosticRun.device_uid == device_uid,
            DiagnosticRun.run_uid == run_uid))
        return HistoryEntry.model_validate(row) if row is not None else None


def list_history(device_uid: UUID, *, kind: DiagnosticKind | None = None,
                 since: datetime | None = None, until: datetime | None = None,
                 limit: int = 20, before: UUID | None = None) -> HistoryPage:
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError("Invalid history page size")
    for stamp in (since, until):
        if stamp is not None and stamp.utcoffset() is None:
            raise ValueError("Timezone-aware timestamp required")
    if since is not None and until is not None and since >= until:
        raise ValueError("Invalid history time range")
    stmt = select(DiagnosticRun).where(DiagnosticRun.device_uid == device_uid)
    if kind is not None:
        stmt = stmt.where(DiagnosticRun.kind == kind)
    if since is not None:
        stmt = stmt.where(DiagnosticRun.created_at >= since)
    if until is not None:
        stmt = stmt.where(DiagnosticRun.created_at < until)
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL statement_timeout = 3000"))
        if before is not None:
            anchor = db.scalar(stmt.where(DiagnosticRun.run_uid == before))
            if anchor is None:
                raise ValueError("Invalid history cursor")
            stmt = stmt.where(tuple_(DiagnosticRun.created_at, DiagnosticRun.run_uid)
                              < tuple_(anchor.created_at, anchor.run_uid))
        rows = db.scalars(stmt.order_by(DiagnosticRun.created_at.desc(),
                                        DiagnosticRun.run_uid.desc()).limit(limit + 1)).all()
        return HistoryPage(entries=[HistoryEntry.model_validate(row) for row in rows[:limit]],
                           has_more=len(rows) > limit)
