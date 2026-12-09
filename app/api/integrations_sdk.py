"""Universal Integration SDK REST API."""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.integrations.sdk import get_connector
from app.models.integration_sdk import IntegrationCollectionRun, IntegrationConnection
from app.security import NetworkPolicyError, enforce_network_policy
from app.services.credentials import decrypt_credentials, encrypt_credentials

router = APIRouter(prefix="/api/integration-sdk", tags=["Integration SDK"])


class ConnectionCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    vendor: Literal["mikrotik", "origo", "cudy", "snmp", "lldp", "fdb", "generic"]
    host: str = Field(..., min_length=1, max_length=120)
    port: int | None = Field(default=None, ge=1, le=65535)
    protocol: str = Field(default="readonly", max_length=32)
    enabled: bool = True
    credentials: dict | None = None
    config: dict = Field(default_factory=dict)
    retry_max_attempts: int = Field(default=3, ge=1, le=10)
    retry_backoff_seconds: int = Field(default=10, ge=1, le=300)
    freshness_ttl_seconds: int = Field(default=300, ge=30, le=86400)


class CollectRequest(BaseModel):
    agent_id: int | None = None


def _serialize_connection(c: IntegrationConnection) -> dict:
    now = datetime.now(timezone.utc)
    age = int((now - c.last_collected_at).total_seconds()) if c.last_collected_at else None
    freshness = (
        "unknown"
        if age is None
        else ("fresh" if age <= c.freshness_ttl_seconds else "stale")
    )
    return {
        "id": c.id,
        "name": c.name,
        "vendor": c.vendor,
        "host": c.host,
        "port": c.port,
        "protocol": c.protocol,
        "enabled": c.enabled,
        "has_credentials": bool(c.credentials_encrypted),
        "config": c.config_json or {},
        "capabilities": c.capabilities_json or [],
        "retry_max_attempts": c.retry_max_attempts,
        "retry_backoff_seconds": c.retry_backoff_seconds,
        "freshness_ttl_seconds": c.freshness_ttl_seconds,
        "freshness": freshness,
        "last_validated_at": c.last_validated_at.isoformat() if c.last_validated_at else None,
        "last_collected_at": c.last_collected_at.isoformat() if c.last_collected_at else None,
        "last_error": c.last_error,
    }


def _serialize_run(r: IntegrationCollectionRun) -> dict:
    return {
        "id": r.id,
        "connection_id": r.connection_id,
        "agent_id": r.agent_id,
        "status": r.status,
        "observations_count": r.observations_count,
        "observations": r.observations_json or [],
        "structured_error": r.structured_error,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
    }


@router.get("/connections")
def list_connections(db: Session = Depends(get_db)):
    rows = list(db.scalars(select(IntegrationConnection).order_by(IntegrationConnection.id.asc())))
    return {"connections": [_serialize_connection(c) for c in rows]}


@router.post("/connections", status_code=201)
def create_connection(payload: ConnectionCreateRequest, db: Session = Depends(get_db)):
    try:
        enforce_network_policy(payload.host)
    except NetworkPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    connector = get_connector(payload.vendor)
    creds = payload.credentials or {}
    caps = connector.discover_capabilities({"host": payload.host, **payload.config}, creds)
    conn = IntegrationConnection(
        name=payload.name.strip(),
        vendor=payload.vendor,
        host=payload.host.strip(),
        port=payload.port,
        protocol=payload.protocol,
        enabled=payload.enabled,
        credentials_encrypted=encrypt_credentials(creds),
        config_json=payload.config,
        capabilities_json=caps,
        retry_max_attempts=payload.retry_max_attempts,
        retry_backoff_seconds=payload.retry_backoff_seconds,
        freshness_ttl_seconds=payload.freshness_ttl_seconds,
    )
    db.add(conn)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Connection name already exists") from None
    db.refresh(conn)
    return {"connection": _serialize_connection(conn)}


@router.post("/connections/{conn_id}/validate")
def validate_connection(conn_id: int, db: Session = Depends(get_db)):
    conn = db.get(IntegrationConnection, conn_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    connector = get_connector(conn.vendor)
    creds = decrypt_credentials(conn.credentials_encrypted)
    ok, err = connector.validate_connection({"host": conn.host, **(conn.config_json or {})}, creds)
    now = datetime.now(timezone.utc)
    conn.last_validated_at = now
    conn.last_error = err.message if err else None
    db.commit()
    return {
        "valid": ok,
        "error": err.to_dict() if err else None,
        "connection": _serialize_connection(conn),
    }


@router.post("/connections/{conn_id}/collect")
def run_collection(conn_id: int, payload: CollectRequest, db: Session = Depends(get_db)):
    conn = db.get(IntegrationConnection, conn_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    if not conn.enabled:
        raise HTTPException(status_code=409, detail="Connection is disabled")
    connector = get_connector(conn.vendor)
    creds = decrypt_credentials(conn.credentials_encrypted)
    now = datetime.now(timezone.utc)
    res = connector.collect_readonly(
        host=conn.host,
        config=conn.config_json or {},
        credentials=creds,
        agent_id=payload.agent_id,
    )
    obs_dicts = [o.to_dict() for o in res.observations]
    run = IntegrationCollectionRun(
        connection_id=conn.id,
        agent_id=payload.agent_id,
        status="completed" if res.ok else "failed",
        observations_count=len(obs_dicts),
        observations_json=obs_dicts,
        structured_error=res.error.to_dict() if res.error else None,
        started_at=now,
        completed_at=datetime.now(timezone.utc),
    )
    db.add(run)
    if res.ok:
        conn.last_collected_at = now
        conn.last_error = None
    else:
        conn.last_error = res.error.message if res.error else "Collection failed"
    db.commit()
    db.refresh(run)
    return {"run": _serialize_run(run), "connection": _serialize_connection(conn)}


@router.get("/connections/{conn_id}/runs")
def list_collection_runs(conn_id: int, limit: int = 20, db: Session = Depends(get_db)):
    conn = db.get(IntegrationConnection, conn_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    bounded = max(1, min(limit, 100))
    rows = list(
        db.scalars(
            select(IntegrationCollectionRun)
            .where(IntegrationCollectionRun.connection_id == conn_id)
            .order_by(IntegrationCollectionRun.created_at.desc())
            .limit(bounded)
        )
    )
    return {"runs": [_serialize_run(r) for r in rows]}
