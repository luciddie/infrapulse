"""Regression tests for v2.2.0-rc.5 scale optimizations, 90d SLA, and lab idempotency."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.monitoring_policy import MonitoringPolicy
from app.models.network_agent import NetworkAgent
from app.models.topology import NeighborObservation, NetworkInterface
from app.services.monitoring_scheduler import compute_monitoring_freshness
from app.services.sla_analytics import compute_device_timeseries, compute_sla_analytics
from app.services.topology_lab import seed_topology_lab_scenario


def _headers() -> dict[str, str]:
    key = settings.api_key.get_secret_value() if settings.api_key else ""
    return {"X-API-Key": key} if key else {}


def test_seed_topology_lab_scenario_idempotent():
    with SessionLocal() as db:
        first = seed_topology_lab_scenario(db)
        second = seed_topology_lab_scenario(db)

        assert first["devices"] == second["devices"]
        assert db.scalar(select(func.count(NetworkAgent.id)).where(NetworkAgent.name == "topology-lab-agent")) == 1
        assert db.scalar(select(func.count(MonitoringPolicy.id)).where(MonitoringPolicy.name == "Lab Core 60s")) == 1
        assert db.scalar(select(func.count(NetworkInterface.id)).where(NetworkInterface.collector == "lldp")) == 2
        assert db.scalar(select(func.count(NeighborObservation.id))) == 2


def test_sla_analytics_90d_window_and_timeseries():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        dev = Device(
            ip_address="192.0.2.77",
            hostname="sla-90d-node",
            status="online",
            last_seen=now - timedelta(minutes=2),
        )
        db.add(dev)
        db.flush()

        db.add_all([
            HealthCheck(device_id=dev.id, status="online", latency_ms=10.0, checked_at=now - timedelta(days=80)),
            HealthCheck(device_id=dev.id, status="no_response", latency_ms=None, checked_at=now - timedelta(days=40)),
            HealthCheck(device_id=dev.id, status="online", latency_ms=15.0, checked_at=now - timedelta(minutes=1)),
        ])
        db.commit()
        dev_id = dev.id

        sla = compute_sla_analytics(db, window="90d", now=now)
        assert sla["window"] == "90d"
        assert sla["total"] >= 1
        row = next(d for d in sla["devices"] if d["device_id"] == dev_id)
        assert row["total_checks"] == 3

        ts = compute_device_timeseries(db, device_id=dev_id, window="90d", now=now)
        assert ts is not None
        assert ts["window"] == "90d"
        assert ts["total_samples"] == 3
        assert len(ts["points"]) == 3

    with TestClient(app) as client:
        r_sla = client.get("/api/analytics/sla?window=90d", headers=_headers())
        assert r_sla.status_code == 200
        assert r_sla.json()["window"] == "90d"

        r_ts = client.get(f"/api/analytics/sla/devices/{dev_id}/timeseries?window=90d", headers=_headers())
        assert r_ts.status_code == 200
        assert r_ts.json()["total_samples"] == 3


def test_compute_monitoring_freshness_uses_latest_check():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        dev = Device(ip_address="192.0.2.88", hostname="fresh-latest", status="online", last_seen=now)
        db.add(dev)
        db.flush()

        db.add_all([
            HealthCheck(device_id=dev.id, status="no_response", latency_ms=None, checked_at=now - timedelta(minutes=20)),
            HealthCheck(device_id=dev.id, status="online", latency_ms=8.2, checked_at=now - timedelta(seconds=20)),
        ])
        db.commit()

        res = compute_monitoring_freshness(db, limit=50)
        entry = next(d for d in res["devices"] if d["device_id"] == dev.id)
        assert entry["state"] == "online"
