"""Regression tests for v2.2.0-rc.2 backend fixes: asset-groups, facets, PDF Cyrillic, CSV safety, schedulers."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.main import app
from app.models.asset import DeviceGroup
from app.models.device import Device
from app.models.integration_sdk import IntegrationCollectionRun, IntegrationConnection
from app.models.network_agent import IntegrationSnapshot
from app.models.report_schedule import ReportSchedule
from app.security import NetworkPolicyError
from app.services.operations_scheduler import (
    run_due_integration_schedules_once,
    run_due_report_schedules_once,
)
from app.services.reports import render_report_csv, render_report_pdf


def test_asset_groups_alias_and_device_facets_and_details_bundle():
    with SessionLocal() as db:
        db.add(DeviceGroup(name="Access Layer", description="Lab switches"))
        dev = Device(
            ip_address="192.0.2.70",
            hostname="sw-access-70",
            vendor="ORIGO",
            category="Managed Switch",
            site="Building-A",
            status="online",
        )
        db.add(dev)
        db.commit()
        dev_id = dev.id

    client = TestClient(app)

    ag = client.get("/api/asset-groups")
    assert ag.status_code == 200
    assert ag.json()["total"] == 1

    facets = client.get("/api/devices/facets")
    assert facets.status_code == 200
    assert "ORIGO" in facets.json()["vendors"]
    assert "Managed Switch" in facets.json()["categories"]
    assert "Building-A" in facets.json()["sites"]

    filtered = client.get("/api/devices?vendor=ORIGO")
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1

    bundle = client.get(f"/api/devices/{dev_id}/details-bundle")
    assert bundle.status_code == 200
    assert bundle.json()["device_id"] == dev_id


def test_csv_formula_injection_and_cyrillic_pdf():
    report = {
        "title": "Отчёт доступности оборудования",
        "generated_at": "2026-12-21T12:00:00Z",
        "window": "24h",
        "columns": ["hostname", "note"],
        "rows": [{"hostname": "Коммутатор-1", "note": "=CMD|'/C calc'!A0"}],
    }
    csv_text = render_report_csv(report).decode("utf-8")
    assert "'=CMD" in csv_text
    assert "Коммутатор-1" in csv_text

    pdf_bytes = render_report_pdf(report)
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes


def test_operations_scheduler_executes_due_reports_and_integrations():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.add(Device(ip_address="192.0.2.71", hostname="sched-node", status="online"))
        sched = ReportSchedule(
            name="Due Daily Inventory",
            report_type="inventory",
            export_format="csv",
            cadence="daily",
            window="24h",
            enabled=True,
            next_run_at=now - timedelta(minutes=5),
        )
        conn = IntegrationConnection(
            name="Due Mock MikroTik",
            vendor="mikrotik",
            host="192.0.2.1",
            enabled=True,
            mock_mode=True,
            schedule_interval_seconds=300,
            next_run_at=now - timedelta(minutes=1),
        )
        db.add_all([sched, conn])
        db.commit()

        rep_ids = run_due_report_schedules_once(db, now=now)
        int_ids = run_due_integration_schedules_once(db, now=now)
        assert len(rep_ids) == 1
        assert len(int_ids) == 1
        assert db.scalars(select(IntegrationSnapshot)).first() is None

    client = TestClient(app)
    runs = client.get("/api/reports/runs")
    assert runs.status_code == 200
    assert runs.json()["total"] == 1
    assert runs.json()["runs"][0]["status"] == "completed"
    run = runs.json()["runs"][0]
    assert run["download_available"] is True
    archived = client.get(f"/api/reports/runs/{run['id']}/download")
    assert archived.status_code == 200
    assert "192.0.2.71" in archived.text


def test_scheduled_collection_rechecks_network_policy(monkeypatch):
    def deny_target(host):
        raise NetworkPolicyError("Target outside allowed networks")

    def unexpected_connector(vendor):
        raise AssertionError("Denied collection must not open a connector")

    monkeypatch.setattr("app.services.operations_scheduler.enforce_network_policy", deny_target)
    monkeypatch.setattr("app.services.operations_scheduler.get_connector", unexpected_connector)
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        conn = IntegrationConnection(
            name="Denied target",
            vendor="generic",
            host="192.0.2.1",
            enabled=True,
            schedule_interval_seconds=300,
            next_run_at=now - timedelta(minutes=1),
        )
        db.add(conn)
        db.commit()

        assert run_due_integration_schedules_once(db, now=now) == []
        run = db.scalar(select(IntegrationCollectionRun))
        assert run.status == "failed"
        assert run.structured_error["code"] == "network_policy_denied"
        assert conn.next_run_at > now
