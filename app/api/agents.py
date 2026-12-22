from datetime import datetime, timezone
from ipaddress import IPv4Address, IPv4Network
import logging
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.network_agent import NetworkAgent
from app.repositories import network_agents as repo
from app.security import NetworkPolicyError, enforce_network_policy, ensure_site_access, get_allowed_site_ids

logger = logging.getLogger("infrapulse.agents")

router = APIRouter(prefix="/api/agents", tags=["Network Agents"])
runtime_router = APIRouter(prefix="/api/agent-runtime", tags=["Agent Runtime"])


class AgentCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    allowed_cidrs: str = Field(default="192.168.0.0/20", max_length=512)
    platform: Literal["windows"] = "windows"
    site_id: int | None = None

    @field_validator("allowed_cidrs")
    @classmethod
    def validate_cidrs(cls, value: str) -> str:
        items = [item.strip() for item in value.split(",") if item.strip()]
        if not items:
            raise ValueError("At least one allowed CIDR is required")
        normalized = [str(IPv4Network(item, strict=True)) for item in items]
        return ",".join(normalized)


class AgentJobCreateRequest(BaseModel):
    agent_id: int
    job_type: Literal["scan_cidr", "scan_segmented", "arp_refresh", "ping_batch", "collector_collect"] = "scan_segmented"
    target_cidr: str = Field(default="192.168.0.0/20", max_length=64)
    interface_ip: str | None = None
    workers: int = Field(default=4, ge=1, le=16)
    resolve_dns: bool = True
    segment_prefix: int | None = Field(default=24, ge=20, le=30)
    completed_segments: list[str] = Field(default_factory=list, max_length=256)
    max_attempts: int = Field(default=3, ge=1, le=10)
    execution_timeout: int | None = Field(default=None, ge=5, le=3600)

    @field_validator("target_cidr")
    @classmethod
    def validate_target_cidr(cls, value: str) -> str:
        net = IPv4Network(value.strip(), strict=False)
        if net.num_addresses > 4096:
            raise ValueError("Maximum supported target network size is /20")
        return str(net)

    @field_validator("interface_ip")
    @classmethod
    def validate_interface_ip(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return str(IPv4Address(value.strip()))


class HeartbeatRequest(BaseModel):
    hostname: str | None = Field(default=None, max_length=255)
    platform: Literal["windows", "linux"] = "windows"
    agent_version: str | None = Field(default=None, max_length=32)
    interfaces: list[dict] = Field(default_factory=list, max_length=64)
    active_interface: dict | None = None
    capabilities: dict = Field(default_factory=dict)


class ProgressRequest(BaseModel):
    lease_token: str | None = Field(default=None, max_length=64)
    progress_done: int = Field(ge=0)
    progress_total: int = Field(ge=1)
    current_segment: str | None = Field(default=None, max_length=64)
    completed_segments: list[str] = Field(default_factory=list, max_length=256)


class DiscoveredHostPayload(BaseModel):
    ip: str
    status: Literal["online", "offline"] = "online"
    mac: str | None = Field(default=None, max_length=32)
    hostname: str | None = Field(default=None, max_length=255)
    vendor: str | None = Field(default=None, max_length=255)
    latency_ms: float | None = None

    @field_validator("ip")
    @classmethod
    def validate_ip(cls, value: str) -> str:
        return str(IPv4Address(value.strip()))


class LeaseHeartbeatRequest(BaseModel):
    lease_token: str | None = Field(default=None, max_length=64)


class JobResultsRequest(BaseModel):
    lease_token: str | None = Field(default=None, max_length=64)
    status: Literal["completed", "cancelled", "failed"] = "completed"
    hosts: list[DiscoveredHostPayload] = Field(default_factory=list, max_length=4096)
    completed_segments: list[str] = Field(default_factory=list, max_length=256)
    error_message: str | None = Field(default=None, max_length=2000)


def require_agent_token(
    x_agent_token: str | None = Header(default=None, alias="X-Agent-Token"),
    db: Session = Depends(get_db),
) -> NetworkAgent:
    agent = repo.authenticate_agent(db, x_agent_token)
    if agent is None:
        logger.warning("event=agent_auth_denied")
        raise HTTPException(status_code=401, detail="Invalid or missing agent token")
    if agent.status == "disabled":
        logger.warning("event=agent_disabled_rejected agent_id=%s", agent.id)
        raise HTTPException(status_code=403, detail="Agent is disabled")
    return agent


@router.get("")
def list_agents_endpoint(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    agents = repo.list_agents(db)
    if site_id is not None:
        agents = [a for a in agents if a.site_id == site_id]
    if allowed is not None:
        agents = [a for a in agents if a.site_id in allowed]
    return {"agents": [repo.serialize_agent(a) for a in agents]}


@router.post("", status_code=201)
def create_agent_endpoint(payload: AgentCreateRequest, request: Request, db: Session = Depends(get_db)):
    if payload.site_id is not None:
        ensure_site_access(request, db, payload.site_id)
    try:
        for cidr in payload.allowed_cidrs.split(","):
            enforce_network_policy(cidr.strip())
        agent, token = repo.create_agent(
            db,
            name=payload.name,
            allowed_cidrs=payload.allowed_cidrs,
            platform=payload.platform,
            site_id=payload.site_id,
        )
        db.commit()
    except NetworkPolicyError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Agent name already exists") from exc

    logger.info("event=agent_registered agent_id=%s name=%s", agent.id, agent.name)
    return {"agent": repo.serialize_agent(agent), "token": token}


@router.post("/{agent_id}/rotate-token")
def rotate_token_endpoint(agent_id: int, db: Session = Depends(get_db)):
    agent = repo.get_agent(db, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    token = repo.rotate_agent_token(db, agent)
    db.commit()
    logger.info("event=agent_token_rotated agent_id=%s", agent.id)
    return {"agent": repo.serialize_agent(agent), "token": token}


@router.post("/{agent_id}/disable")
def disable_agent_endpoint(agent_id: int, db: Session = Depends(get_db)):
    agent = repo.get_agent(db, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    agent.status = "disabled"
    db.commit()
    logger.info("event=agent_disabled agent_id=%s", agent.id)
    return {"agent": repo.serialize_agent(agent)}


@router.post("/{agent_id}/enable")
def enable_agent_endpoint(agent_id: int, db: Session = Depends(get_db)):
    agent = repo.get_agent(db, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    agent.status = "offline"
    db.commit()
    logger.info("event=agent_enabled agent_id=%s", agent.id)
    return {"agent": repo.serialize_agent(agent)}


@router.get("/jobs")
def list_jobs_endpoint(limit: int = 50, db: Session = Depends(get_db)):
    bounded = max(1, min(limit, 200))
    jobs = repo.list_jobs(db, limit=bounded)
    return {"jobs": [repo.serialize_job(j) for j in jobs]}


@router.post("/jobs", status_code=201)
def create_job_endpoint(payload: AgentJobCreateRequest, request: Request, db: Session = Depends(get_db)):
    agent = repo.get_agent(db, payload.agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    ensure_site_access(request, db, agent.site_id)
    if agent.status == "disabled":
        raise HTTPException(status_code=409, detail="Agent is disabled")

    try:
        enforce_network_policy(payload.target_cidr)
    except NetworkPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if not repo.is_cidr_allowed_for_agent(agent, payload.target_cidr):
        raise HTTPException(
            status_code=403,
            detail="Target CIDR is outside this agent's allowed CIDRs",
        )

    job = repo.create_job(
        db,
        agent=agent,
        job_type=payload.job_type,
        target_cidr=payload.target_cidr,
        interface_ip=payload.interface_ip,
        workers=payload.workers,
        resolve_dns=payload.resolve_dns,
        segment_prefix=payload.segment_prefix,
        completed_segments=payload.completed_segments,
        max_attempts=payload.max_attempts,
        execution_timeout=payload.execution_timeout,
    )
    db.commit()
    logger.info("event=agent_job_created job_uid=%s agent_id=%s cidr=%s", job.job_uid, agent.id, job.target_cidr)
    return {"job": repo.serialize_job(job)}


@router.post("/jobs/{job_uid}/cancel")
def cancel_job_endpoint(job_uid: str, db: Session = Depends(get_db)):
    try:
        job = repo.get_job_by_uid(db, job_uid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid job UID") from exc
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status in {"completed", "cancelled", "failed"}:
        return {"job": repo.serialize_job(job)}
    repo.cancel_job(db, job)
    db.commit()
    logger.info("event=agent_job_cancel_requested job_uid=%s", job.job_uid)
    return {"job": repo.serialize_job(job)}


@runtime_router.post("/heartbeat")
def agent_heartbeat(
    payload: HeartbeatRequest,
    agent: NetworkAgent = Depends(require_agent_token),
    db: Session = Depends(get_db),
):
    repo.update_heartbeat(
        db,
        agent,
        hostname=payload.hostname,
        platform=payload.platform,
        agent_version=payload.agent_version,
        interfaces=payload.interfaces,
        active_interface=payload.active_interface,
        capabilities=payload.capabilities,
    )
    db.commit()
    return {"status": "ok", "agent": repo.serialize_agent(agent)}


@runtime_router.post("/jobs/claim")
def agent_claim_job(
    agent: NetworkAgent = Depends(require_agent_token),
    db: Session = Depends(get_db),
):
    job = repo.claim_next_job(db, agent)
    db.commit()
    if job is None:
        return {"job": None}
    payload = repo.serialize_job(job, include_lease=True)
    if job.job_type == "collector_collect" and job.connection_id is not None:
        from app.models.integration_sdk import IntegrationConnection
        conn = db.get(IntegrationConnection, job.connection_id)
        if conn is not None:
            cfg = conn.config_json or {}
            # Never include plaintext passwords or encrypted tokens in job payloads
            payload["collector_spec"] = {
                "connection_id": conn.id,
                "vendor": conn.vendor,
                "host": conn.host,
                "port": conn.port,
                "protocol": conn.protocol,
                "transport": cfg.get("transport", "ssh"),
                "credential_ref": cfg.get("credential_ref"),
                "ssh_host_key_sha256": cfg.get("ssh_host_key_sha256"),
                "require_host_key": cfg.get("require_host_key", True),
                "tls_verify": cfg.get("tls_verify", True),
                "tls_ca_file": cfg.get("tls_ca_file"),
                "allow_insecure_http": cfg.get("allow_insecure_http", False),
                "timeout_seconds": job.execution_timeout,
            }
    return {"job": payload}


@runtime_router.post("/jobs/{job_uid}/progress")
def agent_job_progress(
    job_uid: str,
    payload: ProgressRequest,
    agent: NetworkAgent = Depends(require_agent_token),
    db: Session = Depends(get_db),
):
    try:
        job = repo.get_job_by_uid(db, job_uid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid job UID") from exc
    if job is None or job.agent_id != agent.id:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status in {"completed", "cancelled", "failed"}:
        return {"status": "ok", "job": repo.serialize_job(job)}
    if not repo.verify_job_lease(job, payload.lease_token):
        raise HTTPException(status_code=409, detail="Stale or invalid job lease")
    repo.update_job_progress(
        db,
        job,
        progress_done=payload.progress_done,
        progress_total=payload.progress_total,
        current_segment=payload.current_segment,
        completed_segments=payload.completed_segments,
    )
    db.commit()
    return {"cancel_requested": job.cancel_requested, "job": repo.serialize_job(job)}


@runtime_router.post("/jobs/{job_uid}/lease-heartbeat")
def agent_job_lease_heartbeat(
    job_uid: str,
    payload: LeaseHeartbeatRequest,
    agent: NetworkAgent = Depends(require_agent_token),
    db: Session = Depends(get_db),
):
    try:
        job = repo.get_job_by_uid(db, job_uid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid job UID") from exc
    if job is None or job.agent_id != agent.id:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status in {"completed", "cancelled", "failed"}:
        return {"status": "terminal", "cancel_requested": job.cancel_requested, "job": repo.serialize_job(job)}
    if not repo.verify_job_lease(job, payload.lease_token):
        raise HTTPException(status_code=409, detail="Stale or invalid job lease")
    repo.extend_job_lease(db, job)
    db.commit()
    return {
        "status": "ok",
        "cancel_requested": job.cancel_requested,
        "lease_expires_at": job.lease_expires_at.isoformat() if job.lease_expires_at else None,
    }


class CollectorResultsRequest(BaseModel):
    lease_token: str | None = Field(default=None, max_length=64)
    status: Literal["completed", "failed", "cancelled"] = "completed"
    observations: list[dict] = Field(default_factory=list, max_length=10000)
    structured_error: dict | None = None
    error_message: str | None = Field(default=None, max_length=500)


@runtime_router.post("/jobs/{job_uid}/collector-results")
def agent_collector_results(
    job_uid: str,
    payload: CollectorResultsRequest,
    agent: NetworkAgent = Depends(require_agent_token),
    db: Session = Depends(get_db),
):
    from app.models.integration_sdk import IntegrationCollectionRun, IntegrationConnection
    from app.services.mikrotik_correlation import correlate_mikrotik_observations

    try:
        job = repo.get_job_by_uid(db, job_uid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid job UID") from exc
    if job is None or job.agent_id != agent.id:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status in {"completed", "cancelled", "failed"}:
        return {"status": "ok", "job": repo.serialize_job(job)}
    if not repo.verify_job_lease(job, payload.lease_token):
        raise HTTPException(status_code=409, detail="Stale or invalid job lease")

    now = datetime.now(timezone.utc)
    correlation_summary: dict = {}
    conn = db.get(IntegrationConnection, job.connection_id) if job.connection_id else None
    if payload.status == "completed" and conn is not None:
        if conn.vendor == "mikrotik":
            correlation_summary = correlate_mikrotik_observations(
                db,
                payload.observations,
                source_host=conn.host,
            ).get("correlation", {})
        elif conn.vendor in {"origo", "snmp", "lldp", "fdb"}:
            from app.services.switch_correlation import correlate_switch_observations

            correlation_summary = correlate_switch_observations(
                db,
                payload.observations,
                source_vendor=conn.vendor,
                source_host=conn.host,
            ).get("correlation", {})

    if conn is not None:
        run = IntegrationCollectionRun(
            connection_id=conn.id,
            agent_id=agent.id,
            status=payload.status,
            observations_count=len(payload.observations),
            observations_json=payload.observations[:2000],
            structured_error=payload.structured_error,
            started_at=job.started_at or now,
            completed_at=now,
        )
        db.add(run)
        if payload.status == "completed":
            conn.last_collected_at = now
            conn.last_error = None
        else:
            conn.last_error = payload.error_message or (
                payload.structured_error.get("message") if isinstance(payload.structured_error, dict) else "Collector failed"
            )

    job.status = payload.status
    job.error_message = payload.error_message
    job.failure_reason = (
        None if payload.status == "completed" else ("cancelled" if payload.status == "cancelled" else "collector_error")
    )
    job.lease_token = None
    job.lease_expires_at = None
    job.completed_at = now
    job.updated_at = now
    if payload.status == "completed":
        job.progress_done = job.progress_total
        job.progress_percent = 100.0
    job.result_summary_json = {
        "observations_count": len(payload.observations),
        "correlation": correlation_summary,
    }
    db.commit()
    return {"status": "ok", "job": repo.serialize_job(job)}


@runtime_router.post("/jobs/{job_uid}/results")
def agent_job_results(
    job_uid: str,
    payload: JobResultsRequest,
    agent: NetworkAgent = Depends(require_agent_token),
    db: Session = Depends(get_db),
):
    try:
        job = repo.get_job_by_uid(db, job_uid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid job UID") from exc
    if job is None or job.agent_id != agent.id:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status in {"completed", "cancelled", "failed"}:
        return {"status": "ok", "job": repo.serialize_job(job)}
    if not repo.verify_job_lease(job, payload.lease_token):
        raise HTTPException(status_code=409, detail="Stale or invalid job lease")

    repo.complete_job_with_results(
        db,
        job,
        status=payload.status,
        hosts=[h.model_dump() for h in payload.hosts],
        completed_segments=payload.completed_segments,
        error_message=payload.error_message,
    )
    db.commit()
    logger.info(
        "event=agent_job_finished job_uid=%s status=%s hosts=%s",
        job.job_uid,
        job.status,
        len(payload.hosts),
    )
    return {"status": "ok", "job": repo.serialize_job(job)}
