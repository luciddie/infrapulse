"""Automatic agent-based monitoring policy scheduler with PostgreSQL leader lock."""
from datetime import datetime, timedelta, timezone
import logging
from threading import Event, Lock, Thread

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, engine
from app.models.asset import DeviceGroupMember
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.maintenance import MaintenanceTarget, MaintenanceWindow
from app.models.monitoring_policy import MonitoringPolicy
from app.models.network_agent import AgentJob, NetworkAgent
from app.repositories import network_agents as agent_repo
from app.security import NetworkPolicyError, enforce_network_policy

logger = logging.getLogger("infrapulse.agent_monitoring_scheduler")
_ADVISORY_LOCK_KEY = 918273999


def is_agent_available(agent: NetworkAgent, now: datetime | None = None, stale_seconds: int = 180) -> bool:
    if agent.status != "online":
        return False
    if agent.last_heartbeat_at is None:
        return False
    ref = now or datetime.now(timezone.utc)
    return (ref - agent.last_heartbeat_at).total_seconds() <= stale_seconds


def _active_maintenance_device_uids(db: Session, now: datetime) -> set:
    rows = db.scalars(
        select(MaintenanceTarget.device_uid)
        .join(MaintenanceWindow, MaintenanceTarget.window_uid == MaintenanceWindow.window_uid)
        .where(
            MaintenanceWindow.cancelled_at.is_(None),
            MaintenanceWindow.starts_at <= now,
            MaintenanceWindow.ends_at > now,
        )
    ).all()
    return set(rows)


def resolve_policy_devices(db: Session, policy: MonitoringPolicy) -> list[Device]:
    ids: set[int] = set()
    if isinstance(policy.device_ids_json, list):
        for item in policy.device_ids_json:
            if isinstance(item, int) and item > 0:
                ids.add(item)
    if policy.device_group_id is not None:
        member_ids = db.scalars(
            select(DeviceGroupMember.device_id).where(
                DeviceGroupMember.group_id == policy.device_group_id
            )
        ).all()
        ids.update(member_ids)
    if not ids:
        return []
    stmt = select(Device).where(Device.id.in_(sorted(ids))).order_by(Device.id.asc())
    if policy.site_id is not None:
        stmt = stmt.where(Device.site_id == policy.site_id)
    return list(db.scalars(stmt))


def evaluate_policy_once(db: Session, policy: MonitoringPolicy, now: datetime | None = None) -> dict:
    ref = now or datetime.now(timezone.utc)
    agent = db.get(NetworkAgent, policy.agent_id)
    if agent is None:
        policy.last_error = "Assigned agent not found"
        policy.next_run_at = ref + timedelta(seconds=policy.interval_seconds)
        db.flush()
        return {"enqueued": 0, "skipped_reason": "agent_not_found"}

    if not is_agent_available(agent, ref):
        # Never mark devices offline when the agent itself is unavailable
        policy.last_error = "Agent unavailable"
        policy.next_run_at = ref + timedelta(seconds=policy.interval_seconds)
        db.flush()
        return {"enqueued": 0, "skipped_reason": "agent_unavailable"}

    devices = resolve_policy_devices(db, policy)
    if not devices:
        policy.last_run_at = ref
        policy.next_run_at = ref + timedelta(seconds=policy.interval_seconds)
        policy.last_error = None
        db.flush()
        return {"enqueued": 0, "skipped_reason": "no_devices"}

    maint_uids = _active_maintenance_device_uids(db, ref)
    active_for_agent = int(
        db.scalar(
            select(func.count(AgentJob.id)).where(
                AgentJob.agent_id == agent.id,
                AgentJob.job_type == "ping_batch",
                AgentJob.status.in_(["queued", "running"]),
            )
        )
        or 0
    )
    capacity = max(0, policy.max_concurrent_jobs - active_for_agent)
    enqueued = 0
    skipped_maintenance = 0
    skipped_backpressure = 0
    skipped_dedup = 0

    for dev in devices:
        if dev.device_uid in maint_uids:
            skipped_maintenance += 1
            continue
        target_cidr = f"{dev.ip_address}/32"
        try:
            enforce_network_policy(target_cidr)
        except NetworkPolicyError:
            continue
        if not agent_repo.is_cidr_allowed_for_agent(agent, target_cidr):
            continue

        existing = db.scalar(
            select(AgentJob).where(
                AgentJob.agent_id == agent.id,
                AgentJob.job_type == "ping_batch",
                AgentJob.target_cidr == target_cidr,
                AgentJob.status.in_(["queued", "running"]),
            )
        )
        if existing is not None:
            skipped_dedup += 1
            continue

        if enqueued >= capacity:
            skipped_backpressure += 1
            continue

        agent_repo.create_job(
            db,
            agent=agent,
            job_type="ping_batch",
            target_cidr=target_cidr,
            interface_ip=None,
            workers=1,
            resolve_dns=False,
            segment_prefix=32,
            max_attempts=3,
            execution_timeout=policy.timeout_seconds,
            policy_id=policy.id,
        )
        enqueued += 1

    policy.last_run_at = ref
    policy.next_run_at = ref + timedelta(seconds=policy.interval_seconds)
    policy.last_error = (
        f"Queue backpressure: {skipped_backpressure} deferred"
        if skipped_backpressure > 0
        else None
    )
    if enqueued > 0 or (skipped_backpressure == 0 and skipped_dedup >= 0):
        policy.last_success_at = ref
    db.flush()
    return {
        "enqueued": enqueued,
        "skipped_maintenance": skipped_maintenance,
        "skipped_backpressure": skipped_backpressure,
        "skipped_dedup": skipped_dedup,
    }


def run_scheduler_tick(db: Session, now: datetime | None = None) -> dict:
    ref = now or datetime.now(timezone.utc)
    # Keep persisted agent status consistent when heartbeats go stale
    for ag in db.scalars(select(NetworkAgent).where(NetworkAgent.status == "online")):
        if not is_agent_available(ag, ref):
            ag.status = "offline"
    recovered = agent_repo.recover_expired_jobs(db)
    policies = list(
        db.scalars(
            select(MonitoringPolicy)
            .where(
                MonitoringPolicy.enabled.is_(True),
                MonitoringPolicy.paused.is_(False),
                (MonitoringPolicy.next_run_at.is_(None)) | (MonitoringPolicy.next_run_at <= ref),
            )
            .order_by(MonitoringPolicy.priority.asc(), MonitoringPolicy.id.asc())
        )
    )
    total_enqueued = 0
    for policy in policies:
        res = evaluate_policy_once(db, policy, now=ref)
        total_enqueued += int(res.get("enqueued", 0))
    db.commit()
    return {
        "recovered_jobs": recovered,
        "evaluated_policies": len(policies),
        "enqueued_jobs": total_enqueued,
    }


def compute_monitoring_freshness(db: Session, limit: int = 100) -> dict:
    now = datetime.now(timezone.utc)
    policies = list(db.scalars(select(MonitoringPolicy).order_by(MonitoringPolicy.priority.asc())))
    agents = {a.id: a for a in db.scalars(select(NetworkAgent)).all()}
    device_policy_map: dict[int, MonitoringPolicy] = {}
    for pol in policies:
        for dev in resolve_policy_devices(db, pol):
            device_policy_map.setdefault(dev.id, pol)

    queue_counts = {
        "queued": int(db.scalar(select(func.count(AgentJob.id)).where(AgentJob.status == "queued")) or 0),
        "running": int(db.scalar(select(func.count(AgentJob.id)).where(AgentJob.status == "running")) or 0),
        "failed": int(db.scalar(select(func.count(AgentJob.id)).where(AgentJob.status == "failed")) or 0),
    }

    devices = list(db.scalars(select(Device).order_by(Device.id.asc()).limit(limit)))
    latest_checks_by_device: dict[int, HealthCheck] = {}
    if devices:
        device_ids = [dev.id for dev in devices]
        is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"
        if is_pg:
            rows = db.execute(
                text(
                    """
                    SELECT hc.id, hc.device_id, hc.status, hc.latency_ms, hc.checked_at
                    FROM unnest(CAST(:ids AS integer[])) AS d(id)
                    CROSS JOIN LATERAL (
                        SELECT id, device_id, status, latency_ms, checked_at
                        FROM health_checks
                        WHERE device_id = d.id
                        ORDER BY checked_at DESC, id DESC
                        LIMIT 1
                    ) hc
                    """
                ),
                {"ids": device_ids},
            ).mappings()
            for r in rows:
                latest_checks_by_device[int(r["device_id"])] = HealthCheck(
                    id=int(r["id"]),
                    device_id=int(r["device_id"]),
                    status=str(r["status"]),
                    latency_ms=r["latency_ms"],
                    checked_at=r["checked_at"],
                )
        else:
            latest_ts_subq = (
                select(
                    HealthCheck.device_id.label("device_id"),
                    func.max(HealthCheck.checked_at).label("max_checked_at"),
                )
                .where(HealthCheck.device_id.in_(device_ids))
                .group_by(HealthCheck.device_id)
                .subquery()
            )
            latest_rows = db.scalars(
                select(HealthCheck)
                .join(
                    latest_ts_subq,
                    (HealthCheck.device_id == latest_ts_subq.c.device_id)
                    & (HealthCheck.checked_at == latest_ts_subq.c.max_checked_at),
                )
                .order_by(HealthCheck.id.desc())
            )
            for hc in latest_rows:
                latest_checks_by_device.setdefault(hc.device_id, hc)

    items = []
    for dev in devices:
        pol = device_policy_map.get(dev.id)
        latest_check = latest_checks_by_device.get(dev.id)
        agent = agents.get(pol.agent_id) if pol else None
        ttl = (pol.interval_seconds * 2) if pol else 300
        age_seconds = (
            int((now - latest_check.checked_at).total_seconds())
            if latest_check and latest_check.checked_at
            else None
        )

        if pol and pol.paused:
            freshness_state = "monitoring_paused"
        elif pol and agent is not None and not is_agent_available(agent, now):
            freshness_state = "agent_unavailable"
        elif latest_check is None:
            freshness_state = "unknown"
        elif age_seconds is not None and age_seconds > ttl:
            freshness_state = "stale"
        elif latest_check.status == "online":
            freshness_state = "online"
        else:
            freshness_state = "offline"

        items.append({
            "device_id": dev.id,
            "ip_address": dev.ip_address,
            "hostname": dev.hostname,
            "state": freshness_state,
            "last_checked_at": latest_check.checked_at.isoformat() if latest_check else None,
            "age_seconds": age_seconds,
            "policy_id": pol.id if pol else None,
            "policy_name": pol.name if pol else None,
            "agent_name": agent.name if agent else None,
        })

    return {"queue": queue_counts, "devices": items}


class AgentMonitoringScheduler:
    """Periodic scheduler loop protected by a PostgreSQL advisory leader lock."""

    def __init__(self) -> None:
        self._stop_event = Event()
        self._lock = Lock()
        self._thread: Thread | None = None

    def try_leader_tick(self) -> dict | None:
        is_pg = engine.dialect.name == "postgresql"
        if not is_pg:
            with SessionLocal() as db:
                return run_scheduler_tick(db)

        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock_conn:
            acquired = bool(
                lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _ADVISORY_LOCK_KEY}).scalar()
            )
            if not acquired:
                return None
            try:
                with SessionLocal() as db:
                    return run_scheduler_tick(db)
            finally:
                lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _ADVISORY_LOCK_KEY})

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.try_leader_tick()
            except Exception:
                logger.exception("Agent monitoring scheduler tick failed")
            self._stop_event.wait(settings.agent_monitoring_tick_seconds)

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = Thread(target=self._loop, name="agent-monitoring-scheduler", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=5)
            self._thread = None


agent_monitoring_scheduler = AgentMonitoringScheduler()
