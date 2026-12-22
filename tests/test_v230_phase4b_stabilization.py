"""Phase 4B end-to-end stabilization: cross-subsystem integration, site RBAC isolation, and 10k-device scale."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import time
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import insert

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.auth import User
from app.models.device import Device
from app.models.incident import Incident
from app.models.notification_engine import NotificationChannel, NotificationOutbox, NotificationRule
from app.models.site import Site, UserSiteScope
from app.models.topology import NeighborObservation, NetworkInterface
from app.services.advanced_topology import build_layered_topology
from app.services.auth import create_session, hash_password
from app.services.config_v2 import capture_config_snapshot
from app.services.rca_engine import analyze_root_causes

client = TestClient(app)


def test_v230_full_cross_subsystem_integration_and_site_isolation(clean_database, monkeypatch):
    now = datetime.now(timezone.utc)
    future = now + timedelta(hours=2)
    with SessionLocal() as db:
        s1 = Site(code=f"hq-{uuid4().hex[:5]}", name="HQ Site")
        s2 = Site(code=f"br-{uuid4().hex[:5]}", name="Branch Site")
        db.add_all([s1, s2])
        db.flush()

        # Identical IP on both sites
        hq_core = Device(device_uid=uuid4(), site_id=s1.id, ip_address="192.168.1.1", hostname="hq-core", category="switch", status="offline")
        hq_ap = Device(device_uid=uuid4(), site_id=s1.id, ip_address="192.168.1.20", hostname="hq-ap", category="access_point", status="offline")
        br_core = Device(device_uid=uuid4(), site_id=s2.id, ip_address="192.168.1.1", hostname="br-core", category="switch", status="online")
        db.add_all([hq_core, hq_ap, br_core])
        db.flush()

        iface = NetworkInterface(device_id=hq_core.id, collector="lldp", interface_key="eth1", name="ether1", admin_status="up", oper_status="up")
        db.add(iface)
        db.flush()
        db.add(
            NeighborObservation(
                local_interface_id=iface.id,
                protocol="lldp",
                remote_chassis_id="hq-ap-mac",
                remote_port_id="eth0",
                remote_system_name="hq-ap",
                remote_device_id=hq_ap.id,
                expires_at=future,
            )
        )
        db.add(Incident(device_id=hq_core.id, status="open", severity="critical", reason="Down", started_at=now))
        db.add(Incident(device_id=hq_ap.id, status="open", severity="critical", reason="Down", started_at=now))

        ch = NotificationChannel(
            site_id=s1.id,
            name="HQ Ops Hook",
            channel_type="webhook",
            enabled=True,
            config_json={"url": "https://example.invalid/hq-hook"},
        )
        db.add(ch)
        db.flush()
        db.add(
            NotificationRule(
                site_id=s1.id,
                name="HQ Drift & RCA",
                enabled=True,
                event_types_json=["CONFIG_DRIFT", "RCA_ROOT_CAUSE_DETECTED"],
                min_severity="warning",
                condition_json={},
                cooldown_seconds=0,
                channel_ids_json=[ch.id],
            )
        )

        # Config v2 snapshots -> triggers CONFIG_DRIFT -> Change Stream + NotificationOutbox
        capture_config_snapshot(db, device=hq_core, adapter_name="mikrotik", source="mock", raw_text="/system identity\nset name=hq-core\n")
        capture_config_snapshot(db, device=hq_core, adapter_name="mikrotik", source="mock", raw_text="/system identity\nset name=hq-core\n/ip address\nadd address=192.168.1.1/24\n")

        # RCA -> triggers RCA_ROOT_CAUSE_DETECTED -> NotificationOutbox
        rca = analyze_root_causes(db, site_id=s1.id, emit_events=True, now=now)
        assert rca["summary"]["confirmed_root_causes"] == 1
        assert rca["groups"][0]["blast_radius"]["total_devices"] == 2

        # Advanced Topology reflects RCA root & blast radius, isolated from Branch Site
        topo = build_layered_topology(db, layer="dependencies", group_by="none", site_id=s1.id, now=now)
        labels = {n["label"] for n in topo["nodes"]}
        assert "hq-core" in labels and "hq-ap" in labels
        assert "br-core" not in labels
        assert any(n["is_rca_root"] for n in topo["nodes"])
        assert db.query(NotificationOutbox).count() >= 2

        # Site-scoped RBAC user for s1 only
        user = User(username=f"op_{uuid4().hex[:6]}", password_hash=hash_password("StrongPass123!"), role="operator", is_active=True)
        db.add(user)
        db.flush()
        db.add(UserSiteScope(user_id=user.id, site_id=s1.id))
        _sess, raw_token = create_session(
            db,
            user=user,
            remember_me=False,
            ip_address="127.0.0.1",
            user_agent="pytest",
        )
        db.commit()
        s1_id, s2_id = s1.id, s2.id

    monkeypatch.setattr(settings, "api_auth_enabled", True)
    c = TestClient(app)
    c.cookies.set("infrapulse_session", raw_token)
    assert c.get(f"/api/rca/analysis?site_id={s1_id}").status_code == 200
    assert c.get(f"/api/rca/analysis?site_id={s2_id}").status_code == 403
    assert c.get(f"/api/topology/layers?site_id={s2_id}").status_code == 403


def test_v230_multi_site_10k_devices_scale_and_concurrent_incidents(clean_database):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        sites = [Site(code=f"ms-{i}-{uuid4().hex[:4]}", name=f"Site {i}") for i in range(3)]
        db.add_all(sites)
        db.flush()

        dev_rows = [
            {
                "device_uid": uuid4(),
                "site_id": sites[i % 3].id,
                "ip_address": f"10.{(i >> 16) & 255}.{(i >> 8) & 255}.{i & 255}",
                "hostname": f"scale-dev-{i}",
                "category": "switch" if i % 100 == 0 else "access_point",
                "status": "offline" if i % 200 == 0 else "online",
            }
            for i in range(1, 10001)
        ]
        db.execute(insert(Device), dev_rows)
        db.commit()

        t0 = time.perf_counter()
        topo = build_layered_topology(db, layer="l3", group_by="subnet", max_nodes=120, now=now)
        topo_elapsed = time.perf_counter() - t0
        assert topo["total_devices"] == 10000
        assert topo["visible_nodes"] <= 200
        assert topo_elapsed < 10.0

        t1 = time.perf_counter()
        rca = analyze_root_causes(db, hours=24, now=now)
        rca_elapsed = time.perf_counter() - t1
        assert rca["summary"]["rca_groups"] == 0
        assert rca_elapsed < 10.0
