"""Passive evidence and explicitly requested active diagnostics."""
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.repositories.diagnostic_evidence import collect_passive
from app.services.diagnostic_evidence import PassiveDiagnostics
from app.services.incident_correlation import CorrelationResult, correlate
from app.services.active_diagnostics import (
    ProbeRequest, ProbeResult, ProbeRejected, run_probe,
)

router = APIRouter(prefix="/api/diagnostics", tags=["Diagnostics"])


def _error(status: int, detail: str):
    return HTTPException(status, detail, headers={"Cache-Control": "no-store"})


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