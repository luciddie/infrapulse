"""Read-only diagnostic API; never dispatches network probes."""
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.repositories.diagnostic_evidence import collect_passive
from app.services.diagnostic_evidence import PassiveDiagnostics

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
