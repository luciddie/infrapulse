"""Tests for v2.2.0 Stage 2: Advanced Dashboard layout persistence and widget data."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck


def test_dashboard_layout_persistence_and_widgets_data():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        dev = Device(ip_address="192.0.2.30", hostname="dash-node", status="online")
        db.add(dev)
        db.flush()
        db.add(
            HealthCheck(
                device_id=dev.id,
                status="online",
                latency_ms=14.5,
                checked_at=now - timedelta(minutes=5),
            )
        )
        db.commit()

    client = TestClient(app)

    # 1. Default layout
    r_def = client.get("/api/dashboard/layout")
    assert r_def.status_code == 200
    def_body = r_def.json()
    assert def_body["customized"] is False
    assert len(def_body["widgets"]) >= 3
    assert len(def_body["catalog"]) == 4

    # 2. Save custom layout (reorder + add infrastructure_health)
    custom_widgets = [
        {"id": "w-infra", "type": "infrastructure_health", "title": "Infrastructure Health", "size": "md"},
        {"id": "w-sla", "type": "sla_incidents", "title": "SLA & Incident KPIs", "size": "md"},
    ]
    r_put = client.put("/api/dashboard/layout", json={"widgets": custom_widgets})
    assert r_put.status_code == 200
    assert r_put.json()["customized"] is True
    assert [w["id"] for w in r_put.json()["widgets"]] == ["w-infra", "w-sla"]

    # 3. Persisted layout across requests
    r_get = client.get("/api/dashboard/layout")
    assert r_get.status_code == 200
    assert r_get.json()["customized"] is True
    assert [w["id"] for w in r_get.json()["widgets"]] == ["w-infra", "w-sla"]

    # 4. Widgets data endpoint
    r_data = client.get("/api/dashboard/widgets-data")
    assert r_data.status_code == 200
    d_body = r_data.json()
    assert d_body["infrastructure_health"]["total"] == 1
    assert d_body["infrastructure_health"]["online"] == 1
    assert d_body["performance_latency"]["total_samples"] == 1

    # 5. Reset layout
    r_reset = client.post("/api/dashboard/layout/reset")
    assert r_reset.status_code == 200
    assert r_reset.json()["customized"] is False
