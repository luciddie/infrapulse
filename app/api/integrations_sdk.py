"""Universal Integration SDK REST API."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.integrations.registry import (
    circuit_breaker,
    connector_rate_limiter,
    connector_registry,
    negotiate_agent_capabilities,
)
from app.integrations.sdk import get_connector
from app.models.integration_sdk import IntegrationCollectionRun, IntegrationConnection
from app.models.network_agent import IntegrationSnapshot, NetworkAgent
from app.repositories import network_agents as agent_repo
from app.security import NetworkPolicyError, enforce_network_policy, ensure_site_access, get_allowed_site_ids
from app.services.credentials import decrypt_credentials, encrypt_credentials
from app.services.integration_mock import collect_mock_observations
from app.services.mikrotik_correlation import correlate_mikrotik_observations
from app.services.switch_correlation import correlate_switch_observations

router = APIRouter(prefix="/api/integration-sdk", tags=["Integration SDK"])


class ConnectionCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    vendor: str = Field(..., min_length=1, max_length=32)
    host: str = Field(..., min_length=1, max_length=120)
    site_id: int | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    protocol: str = Field(default="readonly", max_length=32)
    enabled: bool = True
    credentials: dict | None = None
    config: dict = Field(default_factory=dict)
    retry_max_attempts: int = Field(default=3, ge=1, le=10)
    retry_backoff_seconds: int = Field(default=10, ge=1, le=300)
    freshness_ttl_seconds: int = Field(default=300, ge=30, le=86400)
    schedule_interval_seconds: int | None = Field(default=None, ge=60, le=86400)
    mock_mode: bool = False


class ConnectionPatchRequest(BaseModel):
    enabled: bool | None = None
    schedule_interval_seconds: int | None = Field(default=None, ge=60, le=86400)
    clear_schedule: bool = False
    freshness_ttl_seconds: int | None = Field(default=None, ge=30, le=86400)
    mock_mode: bool | None = None
    credentials: dict | None = None
    config: dict | None = None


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
    manifest = connector_registry.get_manifest(c.vendor)
    return {
        "id": c.id,
        "name": c.name,
        "vendor": c.vendor,
        "host": c.host,
        "site_id": c.site_id,
        "port": c.port,
        "protocol": c.protocol,
        "enabled": c.enabled,
        "has_credentials": bool(c.credentials_encrypted),
        "config": c.config_json or {},
        "capabilities": c.capabilities_json or [],
        "contract_version": manifest.contract_version if manifest else "2.0.0",
        "circuit_breaker": circuit_breaker.status(c.id),
        "retry_max_attempts": c.retry_max_attempts,
        "retry_backoff_seconds": c.retry_backoff_seconds,
        "freshness_ttl_seconds": c.freshness_ttl_seconds,
        "freshness": freshness,
        "schedule_interval_seconds": c.schedule_interval_seconds,
        "next_run_at": c.next_run_at.isoformat() if c.next_run_at else None,
        "mock_mode": c.mock_mode,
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


@router.get("/connectors")
def list_connectors():
    return {"connectors": [m.to_dict() for m in connector_registry.list_manifests()]}


@router.get("/connections")
def list_connections(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(IntegrationConnection).order_by(IntegrationConnection.id.asc())
    if site_id is not None:
        stmt = stmt.where(IntegrationConnection.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(IntegrationConnection.site_id.in_(allowed))
    rows = list(db.scalars(stmt))
    return {"connections": [_serialize_connection(c) for c in rows]}


@router.post("/connections", status_code=201)
def create_connection(payload: ConnectionCreateRequest, request: Request, db: Session = Depends(get_db)):
    if payload.site_id is not None:
        ensure_site_access(request, db, payload.site_id)
    if connector_registry.get_manifest(payload.vendor) is None:
        raise HTTPException(status_code=422, detail=f"Unsupported connector vendor: {payload.vendor}")
    try:
        enforce_network_policy(payload.host)
    except NetworkPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    connector = get_connector(payload.vendor)
    creds = payload.credentials or {}
    caps = connector.discover_capabilities({"host": payload.host, **payload.config}, creds)
    now = datetime.now(timezone.utc)
    conn = IntegrationConnection(
        name=payload.name.strip(),
        vendor=payload.vendor,
        host=payload.host.strip(),
        site_id=payload.site_id,
        port=payload.port,
        protocol=payload.protocol,
        enabled=payload.enabled,
        credentials_encrypted=encrypt_credentials(creds),
        config_json=payload.config,
        capabilities_json=caps,
        retry_max_attempts=payload.retry_max_attempts,
        retry_backoff_seconds=payload.retry_backoff_seconds,
        freshness_ttl_seconds=payload.freshness_ttl_seconds,
        schedule_interval_seconds=payload.schedule_interval_seconds,
        next_run_at=(now + timedelta(seconds=payload.schedule_interval_seconds))
        if (payload.enabled and payload.schedule_interval_seconds)
        else None,
        mock_mode=payload.mock_mode,
    )
    db.add(conn)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Connection name already exists") from None
    db.refresh(conn)
    return {"connection": _serialize_connection(conn)}


@router.patch("/connections/{conn_id}")
def update_connection(conn_id: int, payload: ConnectionPatchRequest, db: Session = Depends(get_db)):
    conn = db.get(IntegrationConnection, conn_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    now = datetime.now(timezone.utc)
    if payload.enabled is not None:
        conn.enabled = payload.enabled
    if payload.clear_schedule:
        conn.schedule_interval_seconds = None
        conn.next_run_at = None
    elif payload.schedule_interval_seconds is not None:
        conn.schedule_interval_seconds = payload.schedule_interval_seconds
    if payload.freshness_ttl_seconds is not None:
        conn.freshness_ttl_seconds = payload.freshness_ttl_seconds
    if payload.mock_mode is not None:
        conn.mock_mode = payload.mock_mode
    if payload.config is not None:
        conn.config_json = payload.config
    if payload.credentials is not None:
        conn.credentials_encrypted = encrypt_credentials(payload.credentials)
    conn.next_run_at = (
        (now + timedelta(seconds=conn.schedule_interval_seconds))
        if (conn.enabled and conn.schedule_interval_seconds)
        else None
    )
    db.commit()
    db.refresh(conn)
    return {"connection": _serialize_connection(conn)}


@router.delete("/connections/{conn_id}")
def delete_connection(conn_id: int, db: Session = Depends(get_db)):
    conn = db.get(IntegrationConnection, conn_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    db.delete(conn)
    db.commit()
    return {"deleted": True, "id": conn_id}


@router.post("/connections/{conn_id}/diagnose")
def diagnose_connection(conn_id: int, db: Session = Depends(get_db)):
    conn = db.get(IntegrationConnection, conn_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    checks: list[dict] = []
    recommendations: list[str] = []

    try:
        enforce_network_policy(conn.host)
        checks.append({"check": "network_policy", "ok": True, "detail": f"{conn.host} is within allowed networks"})
    except NetworkPolicyError as exc:
        checks.append({"check": "network_policy", "ok": False, "detail": str(exc)})
        recommendations.append("Update ALLOWED_NETWORKS or use an authorized management IP.")

    has_creds = bool(conn.credentials_encrypted)
    checks.append(
        {
            "check": "credentials",
            "ok": has_creds or conn.mock_mode,
            "detail": "Encrypted credentials stored" if has_creds else ("Mock mode active (no live secrets required)" if conn.mock_mode else "No credentials configured"),
        }
    )
    if not has_creds and not conn.mock_mode:
        recommendations.append("Configure read-only credentials before running live collection.")

    if conn.mock_mode:
        checks.append({"check": "transport", "ok": True, "detail": f"Mock collector ready for {conn.vendor}"})
    elif conn.last_error:
        checks.append({"check": "last_run", "ok": False, "detail": conn.last_error})
        recommendations.append("Inspect structured error in collection runs and verify SSH host-key fingerprint or TLS CA.")
    else:
        checks.append({"check": "last_run", "ok": True, "detail": "No recent collection errors recorded"})

    cb_status = circuit_breaker.status(conn.id)
    if cb_status["state"] == "open":
        checks.append({"check": "circuit_breaker", "ok": False, "detail": f"Circuit open until {cb_status['open_until']}"})
        recommendations.append("Wait for circuit breaker cooldown or validate connectivity before retrying.")
    else:
        checks.append({"check": "circuit_breaker", "ok": True, "detail": f"State: {cb_status['state']}"})

    manifest = connector_registry.get_manifest(conn.vendor)
    overall_ok = all(item["ok"] for item in checks)
    return {
        "connection_id": conn.id,
        "vendor": conn.vendor,
        "contract_version": manifest.contract_version if manifest else "2.0.0",
        "circuit_breaker": cb_status,
        "mock_mode": conn.mock_mode,
        "healthy": overall_ok,
        "checks": checks,
        "recommendations": recommendations,
    }


@router.post("/connections/{conn_id}/validate")
def validate_connection(conn_id: int, db: Session = Depends(get_db)):
    conn = db.get(IntegrationConnection, conn_id)
    if conn is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    now = datetime.now(timezone.utc)
    if conn.mock_mode:
        conn.last_validated_at = now
        conn.last_error = None
        db.commit()
        return {"valid": True, "mock_mode": True, "error": None, "connection": _serialize_connection(conn)}
    connector = get_connector(conn.vendor)
    creds = decrypt_credentials(conn.credentials_encrypted)
    ok, err = connector.validate_connection({"host": conn.host, **(conn.config_json or {})}, creds)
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
    cb_allowed, _cb_state = circuit_breaker.allow_request(conn.id)
    if not cb_allowed:
        raise HTTPException(status_code=429, detail="Connector circuit breaker is open; retry after cooldown")
    allowed_rl, _rl_count = connector_rate_limiter.check_and_record(conn.id)
    if not allowed_rl:
        raise HTTPException(status_code=429, detail="Connector rate limit exceeded; retry in 60s")
    connector = get_connector(conn.vendor)
    creds = decrypt_credentials(conn.credentials_encrypted)
    now = datetime.now(timezone.utc)

    if conn.mock_mode and payload.agent_id is not None:
        raise HTTPException(status_code=409, detail="Mock connections cannot run on a network agent")

    if not conn.mock_mode:
        try:
            enforce_network_policy(conn.host)
        except NetworkPolicyError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    if payload.agent_id is not None:
        agent = db.get(NetworkAgent, payload.agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        if agent.status == "disabled":
            raise HTTPException(status_code=409, detail="Agent is disabled")
        manifest = connector_registry.get_manifest(conn.vendor)
        if manifest is not None:
            ok_cap, cap_reason = negotiate_agent_capabilities(
                getattr(agent, "version", None),
                getattr(agent, "capabilities_json", None),
                manifest,
            )
            if not ok_cap:
                raise HTTPException(status_code=409, detail=cap_reason or "Agent capabilities incompatible with connector")
        target_cidr = f"{conn.host}/32"
        if not agent_repo.is_cidr_allowed_for_agent(agent, target_cidr):
            raise HTTPException(status_code=403, detail="Target host is outside agent allowed CIDRs")
        job = agent_repo.create_job(
            db,
            agent=agent,
            job_type="collector_collect",
            target_cidr=target_cidr,
            interface_ip=None,
            workers=1,
            resolve_dns=False,
            segment_prefix=32,
            max_attempts=conn.retry_max_attempts,
            execution_timeout=120,
            connection_id=conn.id,
        )
        run = IntegrationCollectionRun(
            connection_id=conn.id,
            agent_id=agent.id,
            status="queued",
            observations_count=0,
            observations_json=[],
            started_at=now,
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return {
            "run": _serialize_run(run),
            "job": agent_repo.serialize_job(job),
            "connection": _serialize_connection(conn),
        }

    if conn.mock_mode:
        mock_obs = collect_mock_observations(conn.vendor, conn.host)
        obs_dicts = [o.to_dict() for o in mock_obs]
        run = IntegrationCollectionRun(
            connection_id=conn.id,
            agent_id=None,
            status="completed",
            observations_count=len(obs_dicts),
            observations_json=obs_dicts[:2000],
            structured_error=None,
            started_at=now,
            completed_at=datetime.now(timezone.utc),
        )
        db.add(run)
        conn.last_collected_at = now
        conn.last_error = None
        if conn.schedule_interval_seconds:
            conn.next_run_at = now + timedelta(seconds=conn.schedule_interval_seconds)
        db.commit()
        db.refresh(run)
        return {"run": _serialize_run(run), "connection": _serialize_connection(conn), "mock_mode": True}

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
    run = IntegrationCollectionRun(
        connection_id=conn.id,
        agent_id=None,
        status="completed" if res.ok else "failed",
        observations_count=len(obs_dicts),
        observations_json=obs_dicts[:2000],
        structured_error=res.error.to_dict() if res.error else None,
        started_at=now,
        completed_at=datetime.now(timezone.utc),
    )
    db.add(run)
    if res.ok:
        circuit_breaker.record_success(conn.id)
        conn.last_collected_at = now
        conn.last_error = None
        if conn.schedule_interval_seconds:
            conn.next_run_at = now + timedelta(seconds=conn.schedule_interval_seconds)
    else:
        circuit_breaker.record_failure(conn.id)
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


@router.get("/mikrotik/latest")
def get_mikrotik_latest(db: Session = Depends(get_db)):
    snap = db.get(IntegrationSnapshot, "mikrotik_latest")
    if snap is None:
        return {"available": False, "snapshot": None}
    return {"available": True, "snapshot": snap.payload_json, "updated_at": snap.updated_at.isoformat()}


@router.get("/l2/latest")
def get_l2_latest(db: Session = Depends(get_db)):
    snap = db.get(IntegrationSnapshot, "l2_latest")
    if snap is None:
        return {"available": False, "snapshot": None}
    return {"available": True, "snapshot": snap.payload_json, "updated_at": snap.updated_at.isoformat()}
