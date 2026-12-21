"""Advanced Dashboard layout persistence and aggregated widgets API."""

import json
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.dashboard import DashboardLayout
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.incident import Incident
from app.models.integration_sdk import IntegrationConnection
from app.models.network_agent import AgentJob, NetworkAgent
from app.services.monitoring_scheduler import is_agent_available
from app.services.sla_analytics import compute_sla_analytics

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])

WidgetType = Literal[
    "sla_incidents",
    "performance_latency",
    "agents_integrations",
    "infrastructure_health",
]

WIDGET_CATALOG: list[dict] = [
    {
        "type": "sla_incidents",
        "title": "SLA & Incident KPIs",
        "description": "24h uptime, SLA breaches, open & critical incidents",
        "default_size": "md",
    },
    {
        "type": "performance_latency",
        "title": "Performance & Latency",
        "description": "24h hourly average latency and packet loss trend",
        "default_size": "lg",
    },
    {
        "type": "agents_integrations",
        "title": "Agents & Integrations",
        "description": "Network agent availability, job queue, and integration status",
        "default_size": "md",
    },
    {
        "type": "infrastructure_health",
        "title": "Infrastructure Health",
        "description": "Device status breakdown and monitoring data freshness",
        "default_size": "md",
    },
]

DEFAULT_WIDGETS: list[dict] = [
    {"id": "w-sla-incidents", "type": "sla_incidents", "title": "SLA & Incident KPIs", "size": "md"},
    {"id": "w-agents-integrations", "type": "agents_integrations", "title": "Agents & Integrations", "size": "md"},
    {"id": "w-performance-latency", "type": "performance_latency", "title": "Performance & Latency", "size": "lg"},
]


class DashboardWidgetConfig(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    type: WidgetType
    title: str = Field(..., min_length=1, max_length=80)
    size: Literal["sm", "md", "lg"] = "md"


class DashboardLayoutUpdate(BaseModel):
    widgets: list[DashboardWidgetConfig] = Field(..., max_length=12)


def _owner_key_from_request(request: Request) -> str:
    auth_user = getattr(request.state, "auth_user", None)
    if isinstance(auth_user, dict):
        if auth_user.get("id") is not None:
            return f"user:{auth_user['id']}"
        if auth_user.get("username"):
            return f"actor:{auth_user['username']}"
    return "default"


@router.get("/layout")
def get_dashboard_layout(request: Request, db: Session = Depends(get_db)):
    owner_key = _owner_key_from_request(request)
    row = db.scalar(select(DashboardLayout).where(DashboardLayout.owner_key == owner_key))
    if row is None:
        return {
            "owner_key": owner_key,
            "customized": False,
            "widgets": DEFAULT_WIDGETS,
            "catalog": WIDGET_CATALOG,
        }
    try:
        widgets = json.loads(row.widgets_json)
        if not isinstance(widgets, list):
            widgets = DEFAULT_WIDGETS
    except ValueError:
        widgets = DEFAULT_WIDGETS
    return {
        "owner_key": owner_key,
        "customized": True,
        "widgets": widgets,
        "catalog": WIDGET_CATALOG,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.put("/layout")
def save_dashboard_layout(
    payload: DashboardLayoutUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    owner_key = _owner_key_from_request(request)
    serialized = json.dumps([w.model_dump() for w in payload.widgets])
    row = db.scalar(select(DashboardLayout).where(DashboardLayout.owner_key == owner_key))
    if row is None:
        row = DashboardLayout(owner_key=owner_key, widgets_json=serialized)
        db.add(row)
    else:
        row.widgets_json = serialized
    db.commit()
    db.refresh(row)
    return {
        "owner_key": owner_key,
        "customized": True,
        "widgets": json.loads(row.widgets_json),
        "catalog": WIDGET_CATALOG,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.post("/layout/reset")
def reset_dashboard_layout(request: Request, db: Session = Depends(get_db)):
    owner_key = _owner_key_from_request(request)
    row = db.scalar(select(DashboardLayout).where(DashboardLayout.owner_key == owner_key))
    if row is not None:
        db.delete(row)
        db.commit()
    return {
        "owner_key": owner_key,
        "customized": False,
        "widgets": DEFAULT_WIDGETS,
        "catalog": WIDGET_CATALOG,
    }


@router.get("/widgets-data")
def get_dashboard_widgets_data(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    since_24h = now - timedelta(hours=24)

    sla = compute_sla_analytics(db, window="24h", limit=500, now=now)

    open_incidents = int(
        db.scalar(select(func.count(Incident.id)).where(Incident.status == "open")) or 0
    )
    critical_open = int(
        db.scalar(
            select(func.count(Incident.id)).where(
                Incident.status == "open", Incident.severity == "critical"
            )
        )
        or 0
    )
    acknowledged_open = int(
        db.scalar(
            select(func.count(Incident.id)).where(
                Incident.status == "open", Incident.acknowledged_at.is_not(None)
            )
        )
        or 0
    )
    resolved_24h = int(
        db.scalar(
            select(func.count(Incident.id)).where(
                Incident.status == "resolved", Incident.resolved_at >= since_24h
            )
        )
        or 0
    )

    device_counts = db.execute(
        select(
            func.count(Device.id).label("total"),
            func.sum(case((Device.status == "online", 1), else_=0)).label("online"),
            func.sum(case((Device.status == "offline", 1), else_=0)).label("offline"),
        )
    ).one()

    agents = list(db.scalars(select(NetworkAgent)))
    online_agents = sum(1 for a in agents if is_agent_available(a, now))
    queued_jobs = int(
        db.scalar(select(func.count(AgentJob.id)).where(AgentJob.status == "queued")) or 0
    )
    running_jobs = int(
        db.scalar(select(func.count(AgentJob.id)).where(AgentJob.status == "running")) or 0
    )
    failed_jobs = int(
        db.scalar(select(func.count(AgentJob.id)).where(AgentJob.status == "failed")) or 0
    )

    connections = list(db.scalars(select(IntegrationConnection)))
    healthy_conns = sum(1 for c in connections if c.enabled and not c.last_error)
    error_conns = sum(1 for c in connections if c.enabled and bool(c.last_error))

    # Hourly performance buckets for the last 24h
    hc_rows = db.execute(
        select(HealthCheck.checked_at, HealthCheck.status, HealthCheck.latency_ms)
        .where(HealthCheck.checked_at >= since_24h)
        .order_by(HealthCheck.checked_at.asc())
    ).all()
    buckets: dict[int, dict] = {}
    start_epoch = int(since_24h.timestamp())
    for checked_at, status, latency_ms in hc_rows:
        ts = int((checked_at.replace(tzinfo=timezone.utc) if checked_at.tzinfo is None else checked_at.astimezone(timezone.utc)).timestamp())
        idx = max(0, min(23, (ts - start_epoch) // 3600))
        b = buckets.setdefault(idx, {"total": 0, "online": 0, "latencies": []})
        b["total"] += 1
        if status == "online":
            b["online"] += 1
        if latency_ms is not None:
            b["latencies"].append(float(latency_ms))

    performance_points = []
    for idx in sorted(buckets.keys()):
        b = buckets[idx]
        lats = b["latencies"]
        total = b["total"]
        performance_points.append(
            {
                "hour_start": (since_24h + timedelta(hours=idx)).isoformat(),
                "sample_count": total,
                "avg_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
                "packet_loss_pct": round(((total - b["online"]) / total) * 100.0, 2) if total else None,
            }
        )

    return {
        "generated_at": now.isoformat(),
        "sla_incidents": {
            "avg_uptime_pct": sla["summary"]["avg_uptime_pct"],
            "sla_met_count": sla["summary"]["sla_met_count"],
            "sla_breached_count": sla["summary"]["sla_breached_count"],
            "avg_mttr_seconds": sla["summary"]["avg_mttr_seconds"],
            "open_incidents": open_incidents,
            "critical_open": critical_open,
            "acknowledged_open": acknowledged_open,
            "resolved_24h": resolved_24h,
        },
        "infrastructure_health": {
            "total": int(device_counts.total or 0),
            "online": int(device_counts.online or 0),
            "offline": int(device_counts.offline or 0),
            "unknown": max(0, int(device_counts.total or 0) - int(device_counts.online or 0) - int(device_counts.offline or 0)),
            "insufficient_data_count": sla["summary"]["insufficient_data_count"],
            "stale_count": sla["summary"]["stale_count"],
        },
        "agents_integrations": {
            "total_agents": len(agents),
            "online_agents": online_agents,
            "offline_agents": max(0, len(agents) - online_agents),
            "queued_jobs": queued_jobs,
            "running_jobs": running_jobs,
            "failed_jobs": failed_jobs,
            "total_integrations": len(connections),
            "healthy_integrations": healthy_conns,
            "error_integrations": error_conns,
        },
        "performance_latency": {
            "total_samples": len(hc_rows),
            "points": performance_points,
        },
    }
