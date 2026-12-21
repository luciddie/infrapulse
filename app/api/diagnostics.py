"""Passive evidence and explicitly requested active diagnostics."""
from uuid import UUID
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response, Query
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.repositories.diagnostic_history import (
    HistoryEntry, HistoryPage, DiagnosticKind, save_result, get_history_entry, list_history,
)
from app.repositories.diagnostic_evidence import collect_passive
from app.services.diagnostic_evidence import PassiveDiagnostics
from app.services.incident_correlation import CorrelationResult, correlate
from app.services.network_diagnostics import analyze_topology_diagnostics
from app.services.active_diagnostics import (
    ProbeRequest, ProbeResult, ProbeRejected, run_probe,
)

router = APIRouter(prefix="/api/diagnostics", tags=["Diagnostics"])


def _error(status: int, detail: str):
    return HTTPException(status, detail, headers={"Cache-Control": "no-store"})


@router.get("/topology-analysis")
def topology_diagnostics_analysis(
    device_uid: UUID | None = Query(default=None),
    hours: int = Query(default=24, ge=1, le=720),
    limit: int = Query(default=50, ge=1, le=200),
    response: Response = None,  # type: ignore[assignment]
):
    """Correlate open incidents with observed topology, dependencies, and event timeline."""
    from app.database import SessionLocal

    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    with SessionLocal() as db:
        return analyze_topology_diagnostics(db, device_uid=device_uid, hours=hours, limit=limit)


@router.get("/devices/{device_uid}", response_model=PassiveDiagnostics)
def passive_diagnostics(device_uid: UUID, response: Response):
    """Return bounded recorded evidence for a current inventory UUID."""
    response.headers["Cache-Control"] = "no-store"
    if not settings.api_auth_enabled:
        raise _error(403, "Diagnostics requires API authentication")
    try:
        result = collect_passive(device_uid)
    except (SQLAlchemyError, ValueError):
        raise _error(503, "diagnostic_evidence_unavailable") from None
    if result is None:
        raise _error(404, "device_not_found")
    return result


@router.post("/devices/{device_uid}/probes", response_model=ProbeResult)
def active_probe(device_uid: UUID, request: ProbeRequest, response: Response):
    """Run one explicitly selected inventory probe."""
    response.headers["Cache-Control"] = "no-store"
    try:
        return run_probe(device_uid, request)
    except ProbeRejected as exc:
        raise _error(exc.status_code, exc.detail) from None
    except (SQLAlchemyError, ValueError, OSError):
        raise _error(503, "active_diagnostics_unavailable") from None


@router.get("/devices/{device_uid}/correlation", response_model=CorrelationResult)
def device_correlation(device_uid: UUID, response: Response):
    """Derive bounded hypotheses from one passive evidence snapshot."""
    response.headers["Cache-Control"] = "no-store"
    if not settings.api_auth_enabled:
        raise _error(403, "Diagnostics requires API authentication")
    try:
        snapshot = collect_passive(device_uid)
        if snapshot is None:
            raise _error(404, "device_not_found")
        return correlate(snapshot)
    except (SQLAlchemyError, ValueError):
        raise _error(503, "diagnostic_evidence_unavailable") from None

class HistoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: DiagnosticKind
    probe: ProbeRequest | None = None

    @model_validator(mode="after")
    def validate_probe(self):
        if (self.kind == "active") != (self.probe is not None):
            raise ValueError("Probe configuration required only for active history")
        return self


def _history_auth(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not settings.api_auth_enabled:
        raise _error(403, "Diagnostics requires API authentication")


@router.post("/devices/{device_uid}/history", response_model=HistoryEntry, status_code=201)
def create_history_entry(device_uid: UUID, request: HistoryRequest, response: Response):
    """Explicitly collect and persist a server-generated diagnostic result."""
    _history_auth(response)
    try:
        if request.kind == "active":
            result = run_probe(device_uid, request.probe)
        else:
            result = collect_passive(device_uid)
            if result is None:
                raise _error(404, "device_not_found")
            if request.kind == "correlation":
                result = correlate(result)
        return save_result(result)
    except ProbeRejected as exc:
        raise _error(exc.status_code, exc.detail) from None
    except (SQLAlchemyError, ValueError, OSError):
        raise _error(503, "diagnostic_history_unavailable") from None


@router.get("/devices/{device_uid}/history", response_model=HistoryPage)
def device_history(device_uid: UUID, response: Response,
                   kind: DiagnosticKind | None = None,
                   since: datetime | None = None, until: datetime | None = None,
                   limit: int = Query(default=20, ge=1, le=100),
                   before: UUID | None = None):
    _history_auth(response)
    try:
        return list_history(device_uid, kind=kind, since=since, until=until,
                            limit=limit, before=before)
    except ValueError:
        raise _error(422, "invalid_history_filter") from None
    except SQLAlchemyError:
        raise _error(503, "diagnostic_history_unavailable") from None


@router.get("/devices/{device_uid}/history/{run_uid}", response_model=HistoryEntry)
def history_entry(device_uid: UUID, run_uid: UUID, response: Response):
    _history_auth(response)
    try:
        result = get_history_entry(device_uid, run_uid)
    except SQLAlchemyError:
        raise _error(503, "diagnostic_history_unavailable") from None
    if result is None:
        raise _error(404, "history_entry_not_found")
    return result
