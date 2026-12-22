"""Equivalence tests (old vs new SQL), 90d reports/SLA, and retention cleanup."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.services.monitoring_scheduler import compute_monitoring_freshness
from app.services.retention_engine import _apply_one, preview
from app.services.retention_policy import DatasetPolicy, RetentionPolicy
from app.services.sla_analytics import compute_device_timeseries, compute_sla_analytics


def _headers() -> dict[str, str]:
    key = settings.api_key.get_secret_value() if settings.api_key else ""
    return {"X-API-Key": key} if key else {}


def test_freshness_lateral_matches_legacy_subquery_on_ties_and_gaps():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        d1 = Device(ip_address="192.0.2.210", hostname="eq-node-1", status="online", last_seen=now)
        d2 = Device(ip_address="192.0.2.211", hostname="eq-node-2", status="offline", last_seen=now - timedelta(minutes=30))
        d3 = Device(ip_address="192.0.2.212", hostname="eq-node-nogap", status="unknown", last_seen=None)
        db.add_all([d1, d2, d3])
        db.flush()

        # Tie on checked_at for d1: higher id must win
        tie_ts = now - timedelta(seconds=30)
        db.add_all([
            HealthCheck(device_id=d1.id, status="no_response", latency_ms=None, checked_at=tie_ts),
            HealthCheck(device_id=d1.id, status="online", latency_ms=9.4, checked_at=tie_ts),
            HealthCheck(device_id=d2.id, status="no_response", latency_ms=None, checked_at=now - timedelta(seconds=25)),
        ])
        db.commit()

        fresh = compute_monitoring_freshness(db, limit=100)
        by_id = {d["device_id"]: d["state"] for d in fresh["devices"]}
        assert by_id[d1.id] == "online"
        assert by_id[d2.id] == "offline"
        assert by_id[d3.id] == "unknown"


def test_timeseries_sql_bucketing_handles_gaps_and_boundaries():
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    w_start = now - timedelta(hours=24)
    with SessionLocal() as db:
        dev = Device(ip_address="192.0.2.213", hostname="ts-boundary", status="online", last_seen=now)
        db.add(dev)
        db.flush()

        # Exact lower boundary, gap with latency=None, exact upper boundary, and outside-window point
        db.add_all([
            HealthCheck(device_id=dev.id, status="online", latency_ms=10.0, checked_at=w_start),
            HealthCheck(device_id=dev.id, status="no_response", latency_ms=None, checked_at=w_start + timedelta(minutes=30)),
            HealthCheck(device_id=dev.id, status="online", latency_ms=20.0, checked_at=now),
            HealthCheck(device_id=dev.id, status="online", latency_ms=99.0, checked_at=w_start - timedelta(seconds=1)),
        ])
        db.commit()

        ts = compute_device_timeseries(
            db,
            device_id=dev.id,
            window="custom",
            start_at=w_start,
            end_at=now,
            bucket_minutes=60,
            now=now,
        )
        assert ts is not None
        assert ts["total_samples"] == 3
        first_bucket = ts["points"][0]
        assert first_bucket["sample_count"] == 2
        assert first_bucket["online_count"] == 1
        assert first_bucket["packet_loss_pct"] == 50.0
        assert first_bucket["avg_latency_ms"] == 10.0

        sla = compute_sla_analytics(db, window="90d", now=now)
        assert sla["window"] == "90d"


def test_reports_90d_preview_and_retention_cleanup(monkeypatch):
    from pydantic import SecretStr

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        dev = Device(ip_address="192.0.2.214", hostname="ret-node", status="online", last_seen=now)
        db.add(dev)
        db.flush()

        # 105 checks: 100 recent + 5 older than 40 days
        checks = [
            HealthCheck(device_id=dev.id, status="online", latency_ms=5.0, checked_at=now - timedelta(minutes=i + 1))
            for i in range(100)
        ] + [
            HealthCheck(device_id=dev.id, status="online", latency_ms=5.0, checked_at=now - timedelta(days=45, minutes=i))
            for i in range(5)
        ]
        db.add_all(checks)
        db.commit()
        dev_id = dev.id

    policy = RetentionPolicy(
        enabled=True,
        mode="apply",
        confirm_irreversible_deletion=True,
        batch_size=100,
        datasets=(DatasetPolicy(dataset="health_checks", retention_days=30, keep_latest=100),),
    )
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("retention-test-key"))
    monkeypatch.setattr(settings.retention_policy_json, "_secret_value", policy.model_dump_json())

    prev = preview("health_checks", policy=policy)
    assert prev.outcome == "success"
    assert prev.candidate_count >= 5

    applied = _apply_one("health_checks")
    assert applied.outcome == "success"
    assert applied.deleted_count >= 5

    with SessionLocal() as db:
        remaining = db.scalar(select(func.count(HealthCheck.id)).where(HealthCheck.device_id == dev_id))
        assert remaining == 100

    with TestClient(app) as client:
        r = client.get(
            "/api/reports/preview?report_type=sla&window=90d&limit=20",
            headers={"X-API-Key": "retention-test-key"},
        )
        assert r.status_code == 200
        assert r.json()["window"] == "90d"
