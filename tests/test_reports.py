"""Tests for v2.2.0 Stage 3: Reports Center preview, CSV/PDF export, and schedules."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.device_event import DeviceEvent
from app.models.health_check import HealthCheck
from app.models.incident import Incident


def test_reports_preview_csv_pdf_and_schedules():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        dev = Device(ip_address="192.0.2.40", hostname="rep-sw-1", category="Managed Switch", status="online")
        db.add(dev)
        db.flush()
        db.add(HealthCheck(device_id=dev.id, status="online", latency_ms=7.5, checked_at=now - timedelta(minutes=2)))
        db.add(Incident(device_id=dev.id, status="resolved", severity="warning", reason="Flap", started_at=now - timedelta(hours=2), resolved_at=now - timedelta(hours=1)))
        db.add(DeviceEvent(device_id=dev.id, event_type="DEVICE_ONLINE", source="monitor", details={}, created_at=now - timedelta(minutes=10)))
        db.commit()

    client = TestClient(app)

    for rtype in ("inventory", "availability", "incidents", "sla", "changes"):
        res = client.get(f"/api/reports/preview?report_type={rtype}&window=24h")
        assert res.status_code == 200
        body = res.json()
        assert body["report_type"] == rtype
        assert len(body["columns"]) >= 4
        assert body["total"] >= 1

    csv_res = client.get("/api/reports/export?report_type=sla&format=csv&window=24h")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers["content-type"]
    assert "192.0.2.40" in csv_res.text

    pdf_res = client.get("/api/reports/export?report_type=inventory&format=pdf&window=24h")
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_res.content

    # Schedule lifecycle
    c_res = client.post(
        "/api/reports/schedules",
        json={
            "name": "Weekly SLA PDF",
            "report_type": "sla",
            "export_format": "pdf",
            "cadence": "weekly",
            "window": "7d",
        },
    )
    assert c_res.status_code == 201
    sched_id = c_res.json()["schedule"]["id"]

    run_res = client.post(f"/api/reports/schedules/{sched_id}/run")
    assert run_res.status_code == 200
    assert run_res.json()["generated_rows"] >= 1
    run_id = run_res.json()["run_id"]
    runs = client.get("/api/reports/runs").json()["runs"]
    assert runs[0]["id"] == run_id
    assert runs[0]["download_available"] is True
    archived = client.get(f"/api/reports/runs/{run_id}/download")
    assert archived.status_code == 200
    assert archived.content.startswith(b"%PDF-")
    assert client.get(f"/api/reports/runs/{run_id + 100}/download").status_code == 404

    list_res = client.get("/api/reports/schedules")
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1

    del_res = client.delete(f"/api/reports/schedules/{sched_id}")
    assert del_res.status_code == 200
