from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import secrets
from uuid import UUID

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from app.models.network_agent import AgentJob, NetworkAgent
from app.repositories.devices import get_device_by_ip, upsert_device
from app.repositories.health_checks import create_health_check

HEARTBEAT_STALE_SECONDS = 90


def generate_agent_token() -> str:
    return f"ipagent_{secrets.token_urlsafe(32)}"


def hash_agent_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def effective_agent_status(agent: NetworkAgent, now: datetime | None = None) -> str:
    if agent.status == "disabled":
        return "disabled"
    if agent.last_heartbeat_at is None:
        return "offline"
    ref = now or datetime.now(timezone.utc)
    if (ref - agent.last_heartbeat_at) > timedelta(seconds=HEARTBEAT_STALE_SECONDS):
        return "offline"
    return "online"


def serialize_agent(agent: NetworkAgent, now: datetime | None = None) -> dict:
    ref = now or datetime.now(timezone.utc)
    age_seconds = (
        max(0, int((ref - agent.last_heartbeat_at).total_seconds()))
        if agent.last_heartbeat_at
        else None
    )
    return {
        "id": agent.id,
        "agent_uid": str(agent.agent_uid),
        "name": agent.name,
        "hostname": agent.hostname,
        "platform": agent.platform,
        "agent_version": agent.agent_version,
        "status": effective_agent_status(agent, now=ref),
        "site_id": agent.site_id,
        "heartbeat_age_seconds": age_seconds,
        "allowed_cidrs": agent.allowed_cidrs,
        "interfaces": agent.interfaces_json or [],
        "active_interface": agent.active_interface_json,
        "capabilities": agent.capabilities_json or {},
        "last_heartbeat_at": agent.last_heartbeat_at.isoformat() if agent.last_heartbeat_at else None,
        "created_at": agent.created_at.isoformat() if agent.created_at else None,
    }


def serialize_job(job: AgentJob, *, include_lease: bool = False) -> dict:
    payload = {
        "id": job.id,
        "job_uid": str(job.job_uid),
        "agent_id": job.agent_id,
        "job_type": job.job_type,
        "target_cidr": job.target_cidr,
        "interface_ip": job.interface_ip,
        "workers": job.workers,
        "resolve_dns": job.resolve_dns,
        "segment_prefix": job.segment_prefix,
        "status": job.status,
        "attempt_count": job.attempt_count,
        "max_attempts": job.max_attempts,
        "execution_timeout": job.execution_timeout,
        "lease_expires_at": job.lease_expires_at.isoformat() if job.lease_expires_at else None,
        "last_progress_at": job.last_progress_at.isoformat() if job.last_progress_at else None,
        "next_retry_at": job.next_retry_at.isoformat() if job.next_retry_at else None,
        "failure_reason": job.failure_reason,
        "policy_id": job.policy_id,
        "connection_id": job.connection_id,
        "cancel_requested": job.cancel_requested,
        "progress_done": job.progress_done,
        "progress_total": job.progress_total,
        "progress_percent": job.progress_percent,
        "current_segment": job.current_segment,
        "completed_segments": job.completed_segments_json or [],
        "result_summary": job.result_summary_json,
        "error_message": job.error_message,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }
    if include_lease:
        payload["lease_token"] = job.lease_token
    return payload


def create_agent(
    db: Session,
    *,
    name: str,
    allowed_cidrs: str = "192.168.0.0/20",
    platform: str = "windows",
    site_id: int | None = None,
) -> tuple[NetworkAgent, str]:
    token = generate_agent_token()
    agent = NetworkAgent(
        name=name.strip(),
        platform=platform,
        token_hash=hash_agent_token(token),
        status="offline",
        site_id=site_id,
        allowed_cidrs=allowed_cidrs.strip(),
    )
    db.add(agent)
    db.flush()
    return agent, token


def rotate_agent_token(db: Session, agent: NetworkAgent) -> str:
    token = generate_agent_token()
    agent.token_hash = hash_agent_token(token)
    agent.updated_at = datetime.now(timezone.utc)
    db.flush()
    return token


def authenticate_agent(db: Session, token: str | None) -> NetworkAgent | None:
    if not token:
        return None
    digest = hash_agent_token(token)
    agent = db.scalar(select(NetworkAgent).where(NetworkAgent.token_hash == digest))
    if agent is None:
        return None
    if not hmac.compare_digest(agent.token_hash, digest):
        return None
    return agent


def list_agents(db: Session) -> list[NetworkAgent]:
    return list(db.scalars(select(NetworkAgent).order_by(NetworkAgent.id.asc())))


def get_agent(db: Session, agent_id: int) -> NetworkAgent | None:
    return db.get(NetworkAgent, agent_id)


def update_heartbeat(
    db: Session,
    agent: NetworkAgent,
    *,
    hostname: str | None,
    platform: str,
    agent_version: str | None,
    interfaces: list[dict],
    active_interface: dict | None,
    capabilities: dict | None,
) -> NetworkAgent:
    now = datetime.now(timezone.utc)
    agent.hostname = hostname
    agent.platform = platform
    agent.agent_version = agent_version
    agent.interfaces_json = interfaces
    agent.active_interface_json = active_interface
    agent.capabilities_json = capabilities
    agent.last_heartbeat_at = now
    if agent.status != "disabled":
        agent.status = "online"
    agent.updated_at = now
    db.flush()
    return agent


def is_cidr_allowed_for_agent(agent: NetworkAgent, target_cidr: str) -> bool:
    try:
        candidate = ipaddress.IPv4Network(target_cidr, strict=False)
        allowed = [
            ipaddress.IPv4Network(item.strip(), strict=True)
            for item in agent.allowed_cidrs.split(",")
            if item.strip()
        ]
        return any(candidate.subnet_of(net) for net in allowed)
    except ValueError:
        return False


DEFAULT_EXECUTION_TIMEOUTS: dict[str, int] = {
    "ping_batch": 45,
    "arp_refresh": 90,
    "collector_collect": 120,
    "scan_cidr": 300,
    "scan_segmented": 900,
}

DEFAULT_LEASE_SECONDS: dict[str, int] = {
    "ping_batch": 60,
    "arp_refresh": 120,
    "collector_collect": 150,
    "scan_cidr": 180,
    "scan_segmented": 300,
}


def get_default_execution_timeout(job_type: str) -> int:
    return DEFAULT_EXECUTION_TIMEOUTS.get(job_type, 300)


def get_lease_duration_seconds(job_type: str, execution_timeout: int) -> int:
    base = DEFAULT_LEASE_SECONDS.get(job_type, 180)
    return max(30, min(max(base, execution_timeout + 15), 300))


def compute_retry_backoff_seconds(attempt_count: int) -> int:
    return min(300, 10 * (2 ** max(0, attempt_count - 1)))


def create_job(
    db: Session,
    *,
    agent: NetworkAgent,
    job_type: str,
    target_cidr: str,
    interface_ip: str | None,
    workers: int,
    resolve_dns: bool,
    segment_prefix: int | None,
    completed_segments: list[str] | None = None,
    max_attempts: int = 3,
    execution_timeout: int | None = None,
    policy_id: int | None = None,
    connection_id: int | None = None,
) -> AgentJob:
    network = ipaddress.IPv4Network(target_cidr, strict=False)
    norm_cidr = str(network)
    if job_type == "ping_batch":
        existing = db.scalar(
            select(AgentJob).where(
                AgentJob.agent_id == agent.id,
                AgentJob.job_type == "ping_batch",
                AgentJob.target_cidr == norm_cidr,
                AgentJob.status.in_(["queued", "running"]),
            )
        )
        if existing is not None:
            return existing
    total_hosts = max(1, network.num_addresses - 2) if network.prefixlen < 31 else network.num_addresses
    timeout_val = execution_timeout if execution_timeout is not None else get_default_execution_timeout(job_type)
    job = AgentJob(
        agent_id=agent.id,
        job_type=job_type,
        target_cidr=norm_cidr,
        interface_ip=interface_ip,
        workers=workers,
        resolve_dns=resolve_dns,
        segment_prefix=segment_prefix,
        status="queued",
        attempt_count=0,
        max_attempts=max(1, min(max_attempts, 10)),
        execution_timeout=max(5, min(timeout_val, 3600)),
        policy_id=policy_id,
        connection_id=connection_id,
        progress_done=0,
        progress_total=total_hosts,
        progress_percent=0.0,
        completed_segments_json=completed_segments or [],
    )
    db.add(job)
    db.flush()
    return job


def list_jobs(db: Session, limit: int = 50) -> list[AgentJob]:
    return list(
        db.scalars(select(AgentJob).order_by(AgentJob.created_at.desc()).limit(limit))
    )


def get_job_by_uid(db: Session, job_uid: str | UUID) -> AgentJob | None:
    uid = job_uid if isinstance(job_uid, UUID) else UUID(str(job_uid))
    return db.scalar(select(AgentJob).where(AgentJob.job_uid == uid))


def recover_expired_jobs(db: Session, agent_id: int | None = None) -> int:
    """Recover running jobs whose lease or execution timeout expired, with bounded retries and backoff."""
    now = datetime.now(timezone.utc)
    stmt = select(AgentJob).where(AgentJob.status == "running")
    if agent_id is not None:
        stmt = stmt.where(AgentJob.agent_id == agent_id)
    running_jobs = list(db.scalars(stmt))
    recovered = 0
    for job in running_jobs:
        lease_expired = job.lease_expires_at is not None and job.lease_expires_at < now
        legacy_timeout = (
            job.lease_expires_at is None
            and job.updated_at is not None
            and job.updated_at < now - timedelta(seconds=job.execution_timeout or 600)
        )
        exec_timed_out = (
            job.started_at is not None
            and (now - job.started_at).total_seconds() > (job.execution_timeout or 600)
        )
        if not (lease_expired or legacy_timeout or exec_timed_out):
            continue

        reason = "execution_timeout" if (exec_timed_out and not lease_expired) else "lease_expired"
        if job.attempt_count >= job.max_attempts:
            job.status = "failed"
            job.lease_token = None
            job.lease_expires_at = None
            job.completed_at = now
            job.failure_reason = "max_attempts_exceeded"
            job.error_message = (
                f"Job failed after {job.attempt_count}/{job.max_attempts} attempts ({reason})"
            )
            job.updated_at = now
        else:
            backoff = compute_retry_backoff_seconds(job.attempt_count)
            job.status = "queued"
            job.lease_token = None
            job.lease_expires_at = None
            job.next_retry_at = now + timedelta(seconds=backoff)
            job.failure_reason = reason
            job.updated_at = now
        recovered += 1
    if recovered:
        db.flush()
    return recovered


def claim_next_job(db: Session, agent: NetworkAgent, lease_seconds: int | None = None) -> AgentJob | None:
    recover_expired_jobs(db, agent_id=agent.id)
    now = datetime.now(timezone.utc)
    priority_order = case((AgentJob.job_type == "ping_batch", 0), else_=1)
    job = db.scalar(
        select(AgentJob)
        .where(
            AgentJob.agent_id == agent.id,
            AgentJob.status == "queued",
            (AgentJob.next_retry_at.is_(None)) | (AgentJob.next_retry_at <= now),
        )
        .order_by(priority_order, AgentJob.created_at.asc())
        .limit(1)
    )
    if job is None:
        return None
    if job.cancel_requested:
        job.status = "cancelled"
        job.failure_reason = "cancelled"
        job.completed_at = now
        db.flush()
        return None
    lease_ttl = lease_seconds if lease_seconds is not None else get_lease_duration_seconds(
        job.job_type, job.execution_timeout
    )
    job.status = "running"
    job.attempt_count = (job.attempt_count or 0) + 1
    job.lease_token = secrets.token_urlsafe(24)
    job.lease_expires_at = now + timedelta(seconds=lease_ttl)
    job.started_at = job.started_at or now
    job.last_progress_at = now
    job.next_retry_at = None
    job.updated_at = now
    db.flush()
    return job


def extend_job_lease(db: Session, job: AgentJob) -> AgentJob:
    now = datetime.now(timezone.utc)
    lease_ttl = get_lease_duration_seconds(job.job_type, job.execution_timeout)
    job.lease_expires_at = now + timedelta(seconds=lease_ttl)
    job.last_progress_at = now
    job.updated_at = now
    db.flush()
    return job


def verify_job_lease(job: AgentJob, lease_token: str | None) -> bool:
    """Verify job is currently running and matches the active lease fencing token."""
    if job.status != "running":
        return False
    if job.lease_token is None:
        return True
    if not lease_token:
        return False
    return hmac.compare_digest(job.lease_token, lease_token)


def cancel_job(db: Session, job: AgentJob) -> AgentJob:
    now = datetime.now(timezone.utc)
    job.cancel_requested = True
    if job.status == "queued":
        job.status = "cancelled"
        job.completed_at = now
    job.updated_at = now
    db.flush()
    return job


def update_job_progress(
    db: Session,
    job: AgentJob,
    *,
    progress_done: int,
    progress_total: int,
    current_segment: str | None,
    completed_segments: list[str] | None,
) -> AgentJob:
    total = max(1, progress_total)
    done = max(0, min(progress_done, total))
    job.progress_done = done
    job.progress_total = total
    job.progress_percent = round((done / total) * 100.0, 1)
    job.current_segment = current_segment
    if completed_segments is not None:
        job.completed_segments_json = completed_segments
    now = datetime.now(timezone.utc)
    lease_ttl = get_lease_duration_seconds(job.job_type, job.execution_timeout)
    job.last_progress_at = now
    job.lease_expires_at = now + timedelta(seconds=lease_ttl)
    job.updated_at = now
    db.flush()
    return job


def complete_job_with_results(
    db: Session,
    job: AgentJob,
    *,
    status: str,
    hosts: list[dict],
    completed_segments: list[str] | None,
    error_message: str | None = None,
    failure_reason: str | None = None,
) -> AgentJob:
    if job.status in {"completed", "cancelled", "failed"}:
        return job
    now = datetime.now(timezone.utc)
    online_count = 0
    seen_ips: set[str] = set()

    for host in hosts:
        ip = host.get("ip")
        if not ip or ip in seen_ips:
            continue
        seen_ips.add(ip)
        if job.job_type == "ping_batch":
            agent_row = db.get(NetworkAgent, job.agent_id)
            agent_site_id = agent_row.site_id if agent_row else None
            dev = get_device_by_ip(db, ip, site_id=agent_site_id)
            if dev is not None:
                status_val = "online" if host.get("status") == "online" else "no_response"
                create_health_check(
                    db,
                    dev.id,
                    {
                        "status": status_val,
                        "latency_ms": host.get("latency_ms"),
                    },
                )
                dev.status = status_val
                if status_val == "online":
                    dev.last_seen = now
                    online_count += 1
        elif host.get("status") == "online":
            agent_row = db.get(NetworkAgent, job.agent_id)
            agent_site_id = agent_row.site_id if agent_row else None
            # Upsert online devices; never blindly mark non-responding hosts offline
            upsert_device(
                db,
                {
                    "ip": ip,
                    "site_id": agent_site_id,
                    "mac": host.get("mac"),
                    "hostname": host.get("hostname"),
                    "vendor": host.get("vendor"),
                    "status": "online",
                },
            )
            online_count += 1

    if completed_segments is not None:
        job.completed_segments_json = completed_segments

    job.status = status
    job.error_message = error_message
    if status == "failed":
        job.failure_reason = failure_reason or "agent_error"
    elif status == "cancelled":
        job.failure_reason = "cancelled"
    else:
        job.failure_reason = None
    job.lease_token = None
    job.lease_expires_at = None
    job.completed_at = now
    job.updated_at = now
    if status == "completed":
        job.progress_done = job.progress_total
        job.progress_percent = 100.0
    job.result_summary_json = {
        "submitted_hosts": len(seen_ips),
        "online_devices": online_count,
        "completed_segments_count": len(job.completed_segments_json or []),
    }
    db.flush()
    return job
