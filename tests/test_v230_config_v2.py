"""Phase 4A Configuration Management v2 tests: adapters, SHA-256 dedup, secret redaction, diff, retention, RCA/Notify integration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.config_v2 import ConfigSnapshotV2
from app.models.device import Device
from app.models.incident import Incident
from app.models.infrastructure_change import InfrastructureChange
from app.models.notification_engine import NotificationChannel, NotificationOutbox, NotificationRule
from app.models.site import Site
from app.services.config_v2 import apply_config_v2_retention, capture_config_snapshot, redact_config_secrets
from app.services.rca_engine import analyze_root_causes

client = TestClient(app)


def test_secret_redaction_never_leaks():
    raw = (
        "/ip hotspot user add name=admin password=SuperSecret123\n"
        "snmp-server community private-ro-string RO\n"
        "api_key = \"tok_live_999888\"\n"
    )
    redacted = redact_config_secrets(raw)
    assert "SuperSecret123" not in redacted
    assert "private-ro-string" not in redacted
    assert "tok_live_999888" not in redacted
    assert "[REDACTED]" in redacted


def test_config_v2_adapters_dedup_diff_export_and_integrations(clean_database):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        site = Site(code=f"cfg-{uuid4().hex[:6]}", name="Config Lab")
        db.add(site)
        db.flush()

        dev = Device(
            device_uid=uuid4(),
            site_id=site.id,
            ip_address="10.30.1.1",
            hostname="cfg-mikrotik-01",
            category="switch",
            status="offline",
        )
        db.add(dev)
        db.flush()

        ch = NotificationChannel(
            site_id=site.id,
            name="Cfg Webhook",
            channel_type="webhook",
            enabled=True,
            config_json={"url": "https://example.invalid/cfg-hook"},
        )
        db.add(ch)
        db.flush()
        db.add(
            NotificationRule(
                site_id=site.id,
                name="Config Drift Alert",
                enabled=True,
                event_types_json=["CONFIG_DRIFT"],
                min_severity="warning",
                condition_json={},
                cooldown_seconds=60,
                channel_ids_json=[ch.id],
            )
        )
        db.add(Incident(device_id=dev.id, status="open", severity="critical", reason="Down", started_at=now))
        db.commit()
        dev_id, site_id = dev.id, site.id

    # 1. Adapters endpoint
    res_adapters = client.get("/api/config-v2/adapters")
    assert res_adapters.status_code == 200
    names = {a["name"] for a in res_adapters.json()["adapters"]}
    assert {"mikrotik", "origo", "generic"} <= names

    # 2. Capture v1 with embedded secret
    v1_text = "/system identity\nset name=cfg-mikrotik-01\n/ip address\nadd address=10.30.1.1/24\n/user set admin password=MySecretPass!\n"
    r1 = client.post("/api/config-v2/snapshots", json={"device_id": dev_id, "adapter": "mikrotik", "source": "mock", "raw_text": v1_text})
    assert r1.status_code == 201
    assert r1.json()["deduplicated"] is False
    snap1_id = r1.json()["snapshot"]["id"]

    # 3. Duplicate capture -> SHA-256 deduplication
    r1_dup = client.post("/api/config-v2/snapshots", json={"device_id": dev_id, "adapter": "mikrotik", "source": "mock", "raw_text": v1_text})
    assert r1_dup.status_code == 201
    assert r1_dup.json()["deduplicated"] is True
    assert r1_dup.json()["snapshot"]["id"] == snap1_id

    # 4. Modified capture v2 -> emits CONFIG_DRIFT to Change Stream + NotificationOutbox + RCA correlated_changes
    v2_text = "/system identity\nset name=cfg-mikrotik-01\n/ip address\nadd address=10.30.1.1/24\nadd address=10.30.2.1/24\n/user set admin password=MySecretPass!\n"
    r2 = client.post("/api/config-v2/snapshots", json={"device_id": dev_id, "adapter": "mikrotik", "source": "mock", "raw_text": v2_text})
    assert r2.status_code == 201
    assert r2.json()["changed"] is True
    snap2_id = r2.json()["snapshot"]["id"]

    # 5. Compare & section filter & export (ensure secret NEVER appears)
    cmp_res = client.get(f"/api/config-v2/compare?left_id={snap1_id}&right_id={snap2_id}&section=/ip%20address")
    assert cmp_res.status_code == 200
    assert cmp_res.json()["summary"]["added"] == 1

    exp_res = client.get(f"/api/config-v2/compare/export?left_id={snap1_id}&right_id={snap2_id}")
    assert exp_res.status_code == 200
    assert "MySecretPass!" not in exp_res.text
    assert "+add address=10.30.2.1/24" in exp_res.text

    with SessionLocal() as db:
        assert db.query(InfrastructureChange).filter_by(event_type="CONFIG_DRIFT").count() >= 1
        assert db.query(NotificationOutbox).count() >= 1
        rca = analyze_root_causes(db, site_id=site_id, now=now)
        assert len(rca["groups"][0]["correlated_changes"]) >= 1

        # 6. ORIGO + Generic adapters & retention
        dev_origo = db.get(Device, dev_id)
        old_ts = now - timedelta(days=120)
        capture_config_snapshot(db, device=dev_origo, adapter_name="origo", source="mock", captured_at=old_ts)
        deleted = apply_config_v2_retention(db, keep_last=2, max_age_days=90, site_id=site_id)
        assert deleted == 0  # only 3 total snapshots, keep_last=2 & only 1 older than 90d if index >= 2
        assert db.query(ConfigSnapshotV2).filter_by(device_id=dev_id).count() >= 2
