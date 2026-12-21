"""Scale and performance tests for v2.2.0 analytics, dashboard, and reports across 500, 1000, and 5000 devices."""

from datetime import datetime, timedelta, timezone
import time

from fastapi.testclient import TestClient
import pytest

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck


@pytest.mark.parametrize("device_count", [500, 1000, 5000])
def test_v220_analytics_dashboard_and_reports_scale(device_count: int):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        devices = [
            Device(
                ip_address=f"192.0.{idx // 250}.{(idx % 250) + 1}",
                hostname=f"scale-node-{idx}",
                status="online" if idx % 10 != 0 else "offline",
            )
            for idx in range(device_count)
        ]
        db.add_all(devices)
        db.flush()
        checks = [
            HealthCheck(
                device_id=dev.id,
                status=dev.status,
                latency_ms=8.5 if dev.status == "online" else None,
                checked_at=now - timedelta(minutes=2),
            )
            for dev in devices
        ]
        db.add_all(checks)
        db.commit()

    client = TestClient(app)

    t0 = time.perf_counter()
    sla_res = client.get("/api/analytics/sla?window=24h&limit=100")
    sla_elapsed = time.perf_counter() - t0
    assert sla_res.status_code == 200
    assert sla_res.json()["total"] == device_count
    assert sla_elapsed < 5.0

    t1 = time.perf_counter()
    dash_res = client.get("/api/dashboard/widgets-data")
    dash_elapsed = time.perf_counter() - t1
    assert dash_res.status_code == 200
    assert dash_res.json()["infrastructure_health"]["total"] == device_count
    assert dash_elapsed < 5.0

    t2 = time.perf_counter()
    rep_res = client.get("/api/reports/preview?report_type=sla&window=24h&limit=100")
    rep_elapsed = time.perf_counter() - t2
    assert rep_res.status_code == 200
    assert rep_res.json()["total"] == device_count
    assert rep_elapsed < 5.0
