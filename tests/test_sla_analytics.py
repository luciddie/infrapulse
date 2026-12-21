"""Tests for v2.2.0 Stage 1: Availability & SLA Analytics."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.asset import DeviceGroup, DeviceGroupMember
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.incident import Incident
from app.models.maintenance import MaintenanceTarget, MaintenanceWindow


def test_sla_analytics_windows_maintenance_mttr_mtbf_and_data_quality():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        grp = DeviceGroup(name="Core SLA Group", description="Test SLA group")
        db.add(grp)
        db.flush()

        dev_ok = Device(
            device_uid=uuid4(),
            ip_address="192.0.2.10",
            hostname="core-gw",
            status="online",
        )
        dev_maint = Device(
            device_uid=uuid4(),
            ip_address="192.0.2.11",
            hostname="sw-maint",
            status="online",
        )
        dev_empty = Device(
            device_uid=uuid4(),
            ip_address="192.0.2.12",
            hostname="ap-nodata",
            status="unknown",
        )
        db.add_all([dev_ok, dev_maint, dev_empty])
        db.flush()

        db.add_all([
            DeviceGroupMember(group_id=grp.id, device_id=dev_ok.id),
            DeviceGroupMember(group_id=grp.id, device_id=dev_maint.id),
        ])

        # Fresh health checks for dev_ok (9 online, 1 offline -> 10% packet loss)
        for idx in range(10):
            db.add(
                HealthCheck(
                    device_id=dev_ok.id,
                    status="offline" if idx == 0 else "online",
                    latency_ms=12.5 + idx if idx != 0 else None,
                    checked_at=now - timedelta(minutes=idx),
                )
            )

        # Stale health checks for dev_maint (checked 2 hours ago)
        for idx in range(3):
            db.add(
                HealthCheck(
                    device_id=dev_maint.id,
                    status="online",
                    latency_ms=5.0,
                    checked_at=now - timedelta(hours=2, minutes=idx),
                )
            )

        # Resolved incident on dev_ok (1 hour duration)
        db.add(
            Incident(
                device_id=dev_ok.id,
                status="resolved",
                severity="critical",
                reason="Link down",
                started_at=now - timedelta(hours=3),
                resolved_at=now - timedelta(hours=2),
            )
        )

        # 2-hour incident on dev_maint fully covered by a 2-hour maintenance window
        mw_start = now - timedelta(hours=5)
        mw_end = now - timedelta(hours=3)
        mw_uid = uuid4()
        db.add(
            MaintenanceWindow(
                window_uid=mw_uid,
                created_at=mw_start - timedelta(minutes=10),
                starts_at=mw_start,
                ends_at=mw_end,
                reason="Planned switch upgrade",
                target_type="device",
            )
        )
        db.flush()
        db.add(MaintenanceTarget(window_uid=mw_uid, device_uid=dev_maint.device_uid))
        db.add(
            Incident(
                device_id=dev_maint.id,
                status="resolved",
                severity="warning",
                reason="Reboot during maintenance",
                started_at=mw_start,
                resolved_at=mw_end,
            )
        )
        db.commit()
        dev_ok_id = dev_ok.id
        dev_maint_id = dev_maint.id
        dev_empty_id = dev_empty.id
        grp_id = grp.id

    client = TestClient(app)

    # 1. 24h window across all devices
    res = client.get("/api/analytics/sla?window=24h&sla_target=99.0")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 3
    by_id = {d["device_id"]: d for d in body["devices"]}

    assert by_id[dev_ok_id]["data_quality"] == "ok"
    assert by_id[dev_ok_id]["mttr_seconds"] == 3600.0
    assert by_id[dev_ok_id]["mtbf_seconds"] is not None
    assert by_id[dev_ok_id]["packet_loss_pct"] == 10.0
    assert by_id[dev_ok_id]["sla_met"] is False  # 1h downtime in 24h < 99.0%

    assert by_id[dev_maint_id]["data_quality"] == "stale"
    assert by_id[dev_maint_id]["maintenance_excluded_seconds"] == 7200.0
    assert by_id[dev_maint_id]["effective_downtime_seconds"] == 0.0
    assert by_id[dev_maint_id]["uptime_pct"] == 100.0
    assert by_id[dev_maint_id]["sla_met"] is True

    assert by_id[dev_empty_id]["data_quality"] == "insufficient_data"
    assert by_id[dev_empty_id]["uptime_pct"] is None
    assert by_id[dev_empty_id]["sla_met"] is None

    # 2. Group filtering + 7d / 30d presets
    for win in ("7d", "30d"):
        g_res = client.get(f"/api/analytics/sla?window={win}&group_id={grp_id}")
        assert g_res.status_code == 200
        g_body = g_res.json()
        assert g_body["total"] == 2
        assert len(g_body["groups"]) == 1
        assert g_body["groups"][0]["group_name"] == "Core SLA Group"

    # 3. Custom date range + validation error
    c_start = (now - timedelta(hours=6)).isoformat()
    c_end = now.isoformat()
    custom_res = client.get(
        "/api/analytics/sla",
        params={"window": "custom", "start_at": c_start, "end_at": c_end},
    )
    assert custom_res.status_code == 200
    bad_custom = client.get(
        "/api/analytics/sla",
        params={"window": "custom", "start_at": c_end, "end_at": c_start},
    )
    assert bad_custom.status_code == 422

    # 4. Timeseries latency & packet loss
    ts_res = client.get(f"/api/analytics/sla/devices/{dev_ok_id}/timeseries?window=24h")
    assert ts_res.status_code == 200
    ts_body = ts_res.json()
    assert ts_body["total_samples"] == 10
    assert len(ts_body["points"]) >= 1
