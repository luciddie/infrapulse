"""Monitoring policies CRUD, pause/resume, manual trigger, and freshness API."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.monitoring_policy import MonitoringPolicy
from app.models.network_agent import NetworkAgent
from app.security import ensure_site_access, get_allowed_site_ids
from app.services import monitoring_scheduler as sched

router = APIRouter(prefix="/api/monitoring-policies", tags=["Monitoring Policies"])


class MonitoringPolicyCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    enabled: bool = True
    paused: bool = False
    interval_seconds: int = Field(default=60, ge=15, le=86400)
    priority: int = Field(default=10, ge=1, le=100)
    agent_id: int
    site_id: int | None = None
    device_group_id: int | None = None
    device_ids: list[int] = Field(default_factory=list, max_length=500)
    max_concurrent_jobs: int = Field(default=4, ge=1, le=64)
    timeout_seconds: int = Field(default=45, ge=5, le=600)


class MonitoringPolicyUpdate(BaseModel):
    enabled: bool | None = None
    paused: bool | None = None
    interval_seconds: int | None = Field(default=None, ge=15, le=86400)
    priority: int | None = Field(default=None, ge=1, le=100)
    agent_id: int | None = None
    site_id: int | None = None
    device_group_id: int | None = None
    device_ids: list[int] | None = Field(default=None, max_length=500)
    max_concurrent_jobs: int | None = Field(default=None, ge=1, le=64)
    timeout_seconds: int | None = Field(default=None, ge=5, le=600)


def _serialize_policy(p: MonitoringPolicy) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "enabled": p.enabled,
        "paused": p.paused,
        "interval_seconds": p.interval_seconds,
        "priority": p.priority,
        "agent_id": p.agent_id,
        "site_id": p.site_id,
        "device_group_id": p.device_group_id,
        "device_ids": p.device_ids_json or [],
        "max_concurrent_jobs": p.max_concurrent_jobs,
        "timeout_seconds": p.timeout_seconds,
        "last_run_at": p.last_run_at.isoformat() if p.last_run_at else None,
        "next_run_at": p.next_run_at.isoformat() if p.next_run_at else None,
        "last_success_at": p.last_success_at.isoformat() if p.last_success_at else None,
        "last_error": p.last_error,
    }


@router.get("")
def list_policies(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(MonitoringPolicy).order_by(MonitoringPolicy.priority.asc(), MonitoringPolicy.id.asc())
    if site_id is not None:
        stmt = stmt.where(MonitoringPolicy.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(MonitoringPolicy.site_id.in_(allowed))
    rows = list(db.scalars(stmt))
    return {"policies": [_serialize_policy(p) for p in rows]}


@router.post("", status_code=201)
def create_policy(payload: MonitoringPolicyCreate, request: Request, db: Session = Depends(get_db)):
    agent = db.get(NetworkAgent, payload.agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    effective_site_id = payload.site_id if payload.site_id is not None else agent.site_id
    if effective_site_id is not None:
        ensure_site_access(request, db, effective_site_id)
    now = datetime.now(timezone.utc)
    policy = MonitoringPolicy(
        name=payload.name.strip(),
        enabled=payload.enabled,
        paused=payload.paused,
        interval_seconds=payload.interval_seconds,
        priority=payload.priority,
        agent_id=payload.agent_id,
        site_id=effective_site_id,
        device_group_id=payload.device_group_id,
        device_ids_json=payload.device_ids,
        max_concurrent_jobs=payload.max_concurrent_jobs,
        timeout_seconds=payload.timeout_seconds,
        next_run_at=now,
    )
    db.add(policy)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Monitoring policy name already exists") from None
    db.refresh(policy)
    return {"policy": _serialize_policy(policy)}


@router.patch("/{policy_id}")
def update_policy(policy_id: int, payload: MonitoringPolicyUpdate, db: Session = Depends(get_db)):
    policy = db.get(MonitoringPolicy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    data = payload.model_dump(exclude_unset=True)
    if "agent_id" in data and db.get(NetworkAgent, data["agent_id"]) is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    if "device_ids" in data:
        policy.device_ids_json = data.pop("device_ids")
    for k, v in data.items():
        setattr(policy, k, v)
    db.commit()
    db.refresh(policy)
    return {"policy": _serialize_policy(policy)}


@router.post("/{policy_id}/pause")
def pause_policy(policy_id: int, db: Session = Depends(get_db)):
    policy = db.get(MonitoringPolicy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    policy.paused = True
    db.commit()
    return {"policy": _serialize_policy(policy)}


@router.post("/{policy_id}/resume")
def resume_policy(policy_id: int, db: Session = Depends(get_db)):
    policy = db.get(MonitoringPolicy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    policy.paused = False
    policy.next_run_at = datetime.now(timezone.utc)
    db.commit()
    return {"policy": _serialize_policy(policy)}


@router.post("/{policy_id}/run-now")
def run_policy_now(policy_id: int, db: Session = Depends(get_db)):
    policy = db.get(MonitoringPolicy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    res = sched.evaluate_policy_once(db, policy)
    db.commit()
    db.refresh(policy)
    return {"result": res, "policy": _serialize_policy(policy)}


@router.delete("/{policy_id}")
def delete_policy(policy_id: int, db: Session = Depends(get_db)):
    policy = db.get(MonitoringPolicy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    db.delete(policy)
    db.commit()
    return {"status": "deleted"}


@router.get("/freshness")
def monitoring_freshness(
    limit: int = 100,
    state: Literal["online", "offline", "unknown", "stale", "agent_unavailable", "monitoring_paused"] | None = None,
    db: Session = Depends(get_db),
):
    bounded = max(1, min(limit, 500))
    data = sched.compute_monitoring_freshness(db, limit=bounded)
    counts = {
        "online": 0,
        "offline": 0,
        "unknown": 0,
        "stale": 0,
        "agent_unavailable": 0,
        "monitoring_paused": 0,
    }
    for item in data["devices"]:
        st = item.get("state")
        if st in counts:
            counts[st] += 1
    devices = data["devices"]
    if state is not None:
        devices = [d for d in devices if d.get("state") == state]
    return {"queue": data["queue"], "summary": counts, "devices": devices}
