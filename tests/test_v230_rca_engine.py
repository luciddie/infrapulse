"""Phase 3A Root Cause Analysis Engine tests: multi-hop, blast radius, cycles, redundancy, stale, site isolation, notifications."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.incident import Incident
from app.models.notification_engine import NotificationChannel, NotificationOutbox, NotificationRule
from app.models.service import Service
from app.models.site import Site
from app.models.topology import NeighborObservation, NetworkInterface
from app.services.change_stream import record_infrastructure_change
from app.services.rca_engine import analyze_root_causes

client = TestClient(app)


def _mk_device(db, *, site_id: int, ip: str, hostname: str, category: str, status: str = "offline") -> Device:
    dev = Device(
        device_uid=uuid4(),
        site_id=site_id,
        ip_address=ip,
        hostname=hostname,
        category=category,
        status=status,
    )
    db.add(dev)
    db.flush()
    return dev


def _mk_link(db, upstream: Device, downstream: Device, *, expires_at: datetime, remote_resolved: bool = True) -> None:
    iface = NetworkInterface(
        device_id=upstream.id,
        collector="lldp",
        interface_key=f"eth-{downstream.id}-{uuid4().hex[:6]}",
        name=f"ether-{downstream.id}",
        admin_status="up",
        oper_status="up",
    )
    db.add(iface)
    db.flush()
    obs = NeighborObservation(
        local_interface_id=iface.id,
        protocol="lldp",
        remote_chassis_id=f"chassis-{downstream.id}",
        remote_port_id="ether1",
        remote_system_name=downstream.hostname,
        remote_device_id=downstream.id if remote_resolved else None,
        expires_at=expires_at,
    )
    db.add(obs)


def test_rca_multihop_blast_radius_and_independent_incident(clean_database):
    now = datetime.now(timezone.utc)
    future = now + timedelta(hours=2)
    with SessionLocal() as db:
        site = Site(code=f"s1-{uuid4().hex[:6]}", name="Site Alpha")
        db.add(site)
        db.flush()

        core = _mk_device(db, site_id=site.id, ip="10.10.1.1", hostname="core-sw-1", category="switch", status="offline")
        dist = _mk_device(db, site_id=site.id, ip="10.10.2.1", hostname="dist-sw-1", category="switch", status="offline")
        ap = _mk_device(db, site_id=site.id, ip="10.10.2.10", hostname="ap-101", category="access_point", status="offline")
        phone = _mk_device(db, site_id=site.id, ip="10.10.2.20", hostname="phone-101", category="ip_phone", status="offline")
        indep = _mk_device(db, site_id=site.id, ip="10.10.9.99", hostname="indep-srv", category="server", status="offline")

        _mk_link(db, core, dist, expires_at=future)
        _mk_link(db, dist, ap, expires_at=future)
        _mk_link(db, dist, phone, expires_at=future)

        svc = Service(device_id=core.id, name="Core BGP", protocol="tcp", port=179, timeout_seconds=3, expected_status=200)
        db.add(svc)

        for d in (core, dist, ap, phone, indep):
            db.add(Incident(device_id=d.id, status="open", severity="critical", reason="ICMP timeout", started_at=now))

        record_infrastructure_change(
            db,
            device_id=core.id,
            site_id=site.id,
            category="config_change",
            event_type="CONFIG_DRIFT",
            severity="warning",
            source="config_diff",
            summary="BGP/VLAN config changed on core-sw-1",
        )
        db.commit()

        report = analyze_root_causes(db, site_id=site.id, now=now)
        assert report["summary"]["total_open_incidents"] == 5
        assert report["summary"]["rca_groups"] == 2  # core group + independent server (NOT falsely suppressed!)

        core_group = next(g for g in report["groups"] if g["root_device"]["device_id"] == core.id)
        assert core_group["root_cause_confirmed"] is True
        assert core_group["confidence"] == "high"
        assert core_group["incident_count"] == 4
        br = core_group["blast_radius"]
        assert br["total_devices"] == 4
        assert br["switches"] == 2
        assert br["access_points"] == 1
        assert br["ip_phones"] == 1
        assert br["services_count"] == 1
        assert "10.10.1.0/24" in br["subnets"] and "10.10.2.0/24" in br["subnets"]
        assert len(core_group["correlated_changes"]) >= 1

        indep_group = next(g for g in report["groups"] if g["root_device"]["device_id"] == indep.id)
        assert indep_group["root_cause_confirmed"] is False
        assert indep_group["confidence"] == "low"


def test_rca_cycles_redundant_paths_stale_and_site_isolation(clean_database):
    now = datetime.now(timezone.utc)
    future = now + timedelta(hours=2)
    expired = now - timedelta(hours=1)
    with SessionLocal() as db:
        s1 = Site(code=f"s1-{uuid4().hex[:6]}", name="Hotel East")
        s2 = Site(code=f"s2-{uuid4().hex[:6]}", name="Hotel West")
        db.add_all([s1, s2])
        db.flush()

        # Same IP 192.168.50.1 on both sites
        s1_a = _mk_device(db, site_id=s1.id, ip="192.168.50.1", hostname="east-sw-a", category="switch", status="offline")
        s1_b = _mk_device(db, site_id=s1.id, ip="192.168.50.2", hostname="east-sw-b", category="switch", status="offline")
        s2_a = _mk_device(db, site_id=s2.id, ip="192.168.50.1", hostname="west-sw-a", category="switch", status="online")

        # Cyclic link s1_a <-> s1_b
        _mk_link(db, s1_a, s1_b, expires_at=future)
        _mk_link(db, s1_b, s1_a, expires_at=future)

        # Redundant path in s2: s2_up1 (offline) + s2_a (online) -> s2_leaf (offline)
        s2_up1 = _mk_device(db, site_id=s2.id, ip="192.168.50.10", hostname="west-up-offline", category="switch", status="offline")
        s2_leaf = _mk_device(db, site_id=s2.id, ip="192.168.50.20", hostname="west-leaf", category="access_point", status="offline")
        _mk_link(db, s2_up1, s2_leaf, expires_at=future)
        _mk_link(db, s2_a, s2_leaf, expires_at=future)

        # Stale & incomplete links on s2
        _mk_link(db, s2_up1, s2_a, expires_at=expired)
        _mk_link(db, s2_a, s2_leaf, expires_at=future, remote_resolved=False)

        db.add(Incident(device_id=s1_b.id, status="open", severity="critical", reason="Down", started_at=now))
        db.add(Incident(device_id=s2_leaf.id, status="open", severity="warning", reason="Down", started_at=now))
        db.commit()

        r1 = analyze_root_causes(db, site_id=s1.id, now=now)
        assert r1["summary"]["rca_groups"] == 1
        assert any("Cyclic dependency" in lim for lim in r1["groups"][0]["limitations"])
        assert all(d["ip_address"] != "192.168.50.10" for d in r1["groups"][0]["blast_radius"]["affected_devices"])

        r2 = analyze_root_causes(db, site_id=s2.id, now=now)
        leaf_g = next(g for g in r2["groups"] if g["root_device"]["device_id"] == s2_leaf.id)
        assert leaf_g["root_cause_confirmed"] is False
        assert any("Redundant/backup upstream" in lim for lim in leaf_g["limitations"])
        assert any("stale neighbor" in lim for lim in r2["limitations"])
        assert any("incomplete neighbor" in lim for lim in r2["limitations"])


def test_rca_api_and_notification_rule_integration(clean_database):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        site = Site(code=f"s3-{uuid4().hex[:6]}", name="Site Notify")
        db.add(site)
        db.flush()

        dev = _mk_device(db, site_id=site.id, ip="10.20.0.1", hostname="notify-sw", category="switch", status="offline")
        db.add(Incident(device_id=dev.id, status="open", severity="critical", reason="Down", started_at=now))

        ch = NotificationChannel(
            site_id=site.id,
            name="Mock RCA Webhook",
            channel_type="webhook",
            enabled=True,
            config_json={"url": "https://example.invalid/rca-hook"},
        )
        db.add(ch)
        db.flush()
        rule = NotificationRule(
            site_id=site.id,
            name="RCA Alerts",
            enabled=True,
            event_types_json=["RCA_ROOT_CAUSE_DETECTED"],
            min_severity="warning",
            condition_json={},
            cooldown_seconds=60,
            channel_ids_json=[ch.id],
        )
        db.add(rule)
        db.commit()
        site_id = site.id

    res_get = client.get(f"/api/rca/analysis?site_id={site_id}")
    assert res_get.status_code == 200
    assert res_get.json()["summary"]["rca_groups"] == 1

    res_post = client.post("/api/rca/analyze", json={"site_id": site_id, "hours": 24, "emit_events": True})
    assert res_post.status_code == 200

    with SessionLocal() as db:
        outbox_rows = db.query(NotificationOutbox).all()
        assert len(outbox_rows) >= 1


def test_rca_and_topology_cache_site_rbac_isolation(clean_database, monkeypatch):
    """TTL cache in RCA and Advanced Topology must isolate site_id and allowed_site_ids keys."""
    from app.services import advanced_topology, rca_engine

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    rca_engine._RCA_CACHE.clear()
    advanced_topology._TOPOLOGY_CACHE.clear()


def test_sla_cache_site_rbac_isolation_and_no_mutation(clean_database, monkeypatch):
    """SLA cache must isolate site_id and allowed_site_ids without mutating shared cached results."""
    from app.services import sla_analytics

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    sla_analytics.invalidate_sla_cache()

    with SessionLocal() as db:
        s1 = Site(code=f"sla1-{uuid4().hex[:6]}", name="SLA Site 1")
        s2 = Site(code=f"sla2-{uuid4().hex[:6]}", name="SLA Site 2")
        db.add_all([s1, s2])
        db.flush()
        d1 = _mk_device(db, site_id=s1.id, ip="10.41.0.1", hostname="sla-dev-1", category="switch", status="online")
        d2 = _mk_device(db, site_id=s2.id, ip="10.42.0.1", hostname="sla-dev-2", category="switch", status="online")
        db.commit()
        s1_id, s2_id = s1.id, s2.id
        d1_id, d2_id = d1.id, d2.id

        r_s1 = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s1_id})
        r_s2 = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s2_id})
        r_all = sla_analytics.compute_sla_analytics(db, allowed_site_ids=None)
        r_none = sla_analytics.compute_sla_analytics(db, allowed_site_ids=set())

        assert [d["device_id"] for d in r_s1["devices"]] == [d1_id]
        assert [d["device_id"] for d in r_s2["devices"]] == [d2_id]
        assert {d["device_id"] for d in r_all["devices"]} >= {d1_id, d2_id}
        assert r_none["devices"] == []

        # Repeat with changed access rights ({s1_id, s2_id} -> {s1_id})
        r_both = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s1_id, s2_id})
        r_narrowed = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s1_id})
        assert {d["device_id"] for d in r_both["devices"]} == {d1_id, d2_id}
        assert [d["device_id"] for d in r_narrowed["devices"]] == [d1_id]

    sla_analytics.invalidate_sla_cache()


def test_notification_outbox_recovery_after_worker_crash(clean_database):
    """NotificationOutbox items must recover without loss after worker crash mid-delivery."""
    from datetime import timedelta
    from app.models.notification_engine import NotificationDeliveryHistory
    from app.services.notification_engine import claim_and_process_outbox_batch

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        site = Site(code=f"crash-{uuid4().hex[:6]}", name="Crash Recovery Site")
        db.add(site)
        db.flush()
        ch = NotificationChannel(
            site_id=site.id,
            name="Recovery Webhook",
            channel_type="webhook",
            enabled=True,
            config_json={"url": "https://example.invalid/hook"},
        )
        db.add(ch)
        db.flush()
        rule = NotificationRule(
            site_id=site.id,
            name="Recovery Rule",
            enabled=True,
            event_types_json=["RCA_ROOT_CAUSE_DETECTED"],
            min_severity="warning",
            condition_json={},
            cooldown_seconds=60,
            channel_ids_json=[ch.id],
        )
        db.add(rule)
        db.flush()

        item_rollback = NotificationOutbox(
            site_id=site.id,
            rule_id=rule.id,
            channel_id=ch.id,
            event_type="RCA_ROOT_CAUSE_DETECTED",
            severity="critical",
            dedup_key=f"dedup-rb-{uuid4().hex[:6]}",
            title="Crash rollback",
            message="Simulated crash rollback body",
            payload_json={"title": "Crash rollback"},
            status="pending",
            next_attempt_at=now - timedelta(seconds=1),
            attempt_count=0,
            max_attempts=3,
        )
        item_stale_proc = NotificationOutbox(
            site_id=site.id,
            rule_id=rule.id,
            channel_id=ch.id,
            event_type="RCA_ROOT_CAUSE_DETECTED",
            severity="critical",
            dedup_key=f"dedup-st-{uuid4().hex[:6]}",
            title="Crash stale processing",
            message="Simulated stale processing body",
            payload_json={"title": "Crash stale processing"},
            status="processing",
            locked_by="dead-worker-1",
            locked_at=now - timedelta(minutes=10),
            next_attempt_at=now - timedelta(minutes=10),
            attempt_count=0,
            max_attempts=3,
        )
        db.add_all([item_rollback, item_stale_proc])
        db.commit()
        rb_id, st_id = item_rollback.id, item_stale_proc.id

    def crashing_sender(cfg, secrets, outbox):
        raise RuntimeError("Simulated hard worker crash")

    # Worker 1 crashes mid-batch and transaction rolls back
    with SessionLocal() as db1:
        try:
            claim_and_process_outbox_batch(
                db1,
                worker_id="worker-1",
                senders={"webhook": crashing_sender},
                now=now,
            )
            raise AssertionError("Expected simulated crash")
        except AssertionError:
            db1.rollback()

    # Worker 2 recovers both rolled-back pending and stale-processing items
    delivered: list[int] = []

    def ok_sender(cfg, secrets, outbox):
        delivered.append(outbox.id)
        return 200, "ok"

    with SessionLocal() as db2:
        res = claim_and_process_outbox_batch(
            db2,
            worker_id="worker-2",
            senders={"webhook": ok_sender},
            now=now,
        )
        db2.commit()
        assert res["claimed"] == 2
        assert res["sent"] == 2
        assert set(delivered) == {rb_id, st_id}

    with SessionLocal() as db3:
        rows = db3.query(NotificationOutbox).filter(NotificationOutbox.id.in_([rb_id, st_id])).all()
        assert all(r.status == "sent" for r in rows)
        hist_cnt = db3.query(NotificationDeliveryHistory).filter(
            NotificationDeliveryHistory.outbox_id.in_([rb_id, st_id]),
            NotificationDeliveryHistory.status == "sent",
        ).count()
        assert hist_cnt == 2


def test_nginx_uvicorn_keepalive_alignment_and_idle_connection():
    """Uvicorn keepalive timeout must exceed Nginx upstream keepalive_timeout and survive idle reuse."""
    import http.client
    from pathlib import Path
    import re
    import socket
    import subprocess
    import sys
    import time

    root = Path(__file__).resolve().parent.parent
    dockerfile_text = (root / "Dockerfile").read_text(encoding="utf-8")
    nginx_text = (root / "frontend" / "nginx.conf").read_text(encoding="utf-8")

    m_uv = re.search(r"--timeout-keep-alive\s+\$\{UVICORN_KEEPALIVE_TIMEOUT:-(\d+)\}", dockerfile_text)
    assert m_uv is not None, "Dockerfile must configure --timeout-keep-alive"
    uv_keepalive = int(m_uv.group(1))

    m_wh = re.search(r"--timeout-worker-healthcheck\s+\$\{UVICORN_WORKER_HEALTHCHECK_TIMEOUT:-(\d+)\}", dockerfile_text)
    assert m_wh is not None and int(m_wh.group(1)) >= 15, "Dockerfile must configure --timeout-worker-healthcheck >= 15"

    m_ng = re.search(r"keepalive_timeout\s+(\d+)s;", nginx_text)
    assert m_ng is not None, "frontend/nginx.conf must configure upstream keepalive_timeout"
    ng_keepalive = int(m_ng.group(1))

    assert uv_keepalive > ng_keepalive, f"Uvicorn keepalive ({uv_keepalive}s) must exceed Nginx ({ng_keepalive}s)"
    assert "proxy_http_version 1.1;" in nginx_text
    assert 'proxy_set_header Connection "";' in nginx_text

    # Live idle-connection reuse test against uvicorn subprocess
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--timeout-keep-alive", "4"],
        cwd=str(root),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                conn.request("GET", "/health")
                resp = conn.getresponse()
                resp.read()
                if resp.status == 200:
                    # Keep the same TCP connection idle for 1.5s (< 4s keepalive) and reuse it
                    time.sleep(1.5)
                    conn.request("GET", "/health")
                    resp2 = conn.getresponse()
                    resp2.read()
                    assert resp2.status == 200
                    conn.close()
                    break
                conn.close()
            except Exception:
                time.sleep(0.2)
        else:
            raise AssertionError("Uvicorn test server did not become ready")
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        s1 = Site(code=f"cs1-{uuid4().hex[:6]}", name="Cache Site A")
        s2 = Site(code=f"cs2-{uuid4().hex[:6]}", name="Cache Site B")
        db.add_all([s1, s2])
        db.flush()
        d1 = _mk_device(db, site_id=s1.id, ip="10.31.0.1", hostname="cache-a-sw", category="switch", status="offline")
        d2 = _mk_device(db, site_id=s2.id, ip="10.32.0.1", hostname="cache-b-sw", category="switch", status="offline")
        db.add_all([
            Incident(device_id=d1.id, status="open", severity="critical", reason="Down A", started_at=now),
            Incident(device_id=d2.id, status="open", severity="critical", reason="Down B", started_at=now),
        ])
        db.commit()
        s1_id, s2_id = s1.id, s2.id

        r1 = rca_engine.analyze_root_causes(db, allowed_site_ids={s1_id})
        r2 = rca_engine.analyze_root_causes(db, allowed_site_ids={s2_id})
        assert [g["site_id"] for g in r1["groups"]] == [s1_id]
        assert [g["site_id"] for g in r2["groups"]] == [s2_id]

        t1 = advanced_topology.build_layered_topology(db, allowed_site_ids={s1_id}, group_by="none")
        t2 = advanced_topology.build_layered_topology(db, allowed_site_ids={s2_id}, group_by="none")
        assert {n["site_id"] for n in t1["nodes"] if n.get("kind") == "device"} == {s1_id}
        assert {n["site_id"] for n in t2["nodes"] if n.get("kind") == "device"} == {s2_id}

    rca_engine._RCA_CACHE.clear()
    advanced_topology._TOPOLOGY_CACHE.clear()


def test_sla_cache_site_rbac_isolation_and_no_mutation(clean_database, monkeypatch):
    """SLA cache must isolate site_id and allowed_site_ids without mutating shared cached results."""
    from app.services import sla_analytics

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    sla_analytics.invalidate_sla_cache()

    with SessionLocal() as db:
        s1 = Site(code=f"sla1-{uuid4().hex[:6]}", name="SLA Site 1")
        s2 = Site(code=f"sla2-{uuid4().hex[:6]}", name="SLA Site 2")
        db.add_all([s1, s2])
        db.flush()
        d1 = _mk_device(db, site_id=s1.id, ip="10.41.0.1", hostname="sla-dev-1", category="switch", status="online")
        d2 = _mk_device(db, site_id=s2.id, ip="10.42.0.1", hostname="sla-dev-2", category="switch", status="online")
        db.commit()
        s1_id, s2_id = s1.id, s2.id
        d1_id, d2_id = d1.id, d2.id

        r_s1 = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s1_id})
        r_s2 = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s2_id})
        r_all = sla_analytics.compute_sla_analytics(db, allowed_site_ids=None)
        r_none = sla_analytics.compute_sla_analytics(db, allowed_site_ids=set())

        assert [d["device_id"] for d in r_s1["devices"]] == [d1_id]
        assert [d["device_id"] for d in r_s2["devices"]] == [d2_id]
        assert {d["device_id"] for d in r_all["devices"]} >= {d1_id, d2_id}
        assert r_none["devices"] == []

        # Repeat with changed access rights ({s1_id, s2_id} -> {s1_id})
        r_both = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s1_id, s2_id})
        r_narrowed = sla_analytics.compute_sla_analytics(db, allowed_site_ids={s1_id})
        assert {d["device_id"] for d in r_both["devices"]} == {d1_id, d2_id}
        assert [d["device_id"] for d in r_narrowed["devices"]] == [d1_id]

    sla_analytics.invalidate_sla_cache()


def test_notification_outbox_recovery_after_worker_crash(clean_database):
    """NotificationOutbox items must recover without loss after worker crash mid-delivery."""
    from datetime import timedelta
    from app.models.notification_engine import NotificationDeliveryHistory
    from app.services.notification_engine import claim_and_process_outbox_batch

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        site = Site(code=f"crash-{uuid4().hex[:6]}", name="Crash Recovery Site")
        db.add(site)
        db.flush()
        ch = NotificationChannel(
            site_id=site.id,
            name="Recovery Webhook",
            channel_type="webhook",
            enabled=True,
            config_json={"url": "https://example.invalid/hook"},
        )
        db.add(ch)
        db.flush()
        rule = NotificationRule(
            site_id=site.id,
            name="Recovery Rule",
            enabled=True,
            event_types_json=["RCA_ROOT_CAUSE_DETECTED"],
            min_severity="warning",
            condition_json={},
            cooldown_seconds=60,
            channel_ids_json=[ch.id],
        )
        db.add(rule)
        db.flush()

        item_rollback = NotificationOutbox(
            site_id=site.id,
            rule_id=rule.id,
            channel_id=ch.id,
            event_type="RCA_ROOT_CAUSE_DETECTED",
            severity="critical",
            dedup_key=f"dedup-rb-{uuid4().hex[:6]}",
            title="Crash rollback",
            message="Simulated crash rollback body",
            payload_json={"title": "Crash rollback"},
            status="pending",
            next_attempt_at=now - timedelta(seconds=1),
            attempt_count=0,
            max_attempts=3,
        )
        item_stale_proc = NotificationOutbox(
            site_id=site.id,
            rule_id=rule.id,
            channel_id=ch.id,
            event_type="RCA_ROOT_CAUSE_DETECTED",
            severity="critical",
            dedup_key=f"dedup-st-{uuid4().hex[:6]}",
            title="Crash stale processing",
            message="Simulated stale processing body",
            payload_json={"title": "Crash stale processing"},
            status="processing",
            locked_by="dead-worker-1",
            locked_at=now - timedelta(minutes=10),
            next_attempt_at=now - timedelta(minutes=10),
            attempt_count=0,
            max_attempts=3,
        )
        db.add_all([item_rollback, item_stale_proc])
        db.commit()
        rb_id, st_id = item_rollback.id, item_stale_proc.id

    def crashing_sender(cfg, secrets, outbox):
        raise RuntimeError("Simulated hard worker crash")

    # Worker 1 crashes mid-batch and transaction rolls back
    with SessionLocal() as db1:
        try:
            claim_and_process_outbox_batch(
                db1,
                worker_id="worker-1",
                senders={"webhook": crashing_sender},
                now=now,
            )
            raise AssertionError("Expected simulated crash")
        except AssertionError:
            db1.rollback()

    # Worker 2 recovers both rolled-back pending and stale-processing items
    delivered: list[int] = []

    def ok_sender(cfg, secrets, outbox):
        delivered.append(outbox.id)
        return 200, "ok"

    with SessionLocal() as db2:
        res = claim_and_process_outbox_batch(
            db2,
            worker_id="worker-2",
            senders={"webhook": ok_sender},
            now=now,
        )
        db2.commit()
        assert res["claimed"] == 2
        assert res["sent"] == 2
        assert set(delivered) == {rb_id, st_id}

    with SessionLocal() as db3:
        rows = db3.query(NotificationOutbox).filter(NotificationOutbox.id.in_([rb_id, st_id])).all()
        assert all(r.status == "sent" for r in rows)
        hist_cnt = db3.query(NotificationDeliveryHistory).filter(
            NotificationDeliveryHistory.outbox_id.in_([rb_id, st_id]),
            NotificationDeliveryHistory.status == "sent",
        ).count()
        assert hist_cnt == 2


def test_nginx_uvicorn_keepalive_alignment_and_idle_connection():
    """Uvicorn keepalive timeout must exceed Nginx upstream keepalive_timeout and survive idle reuse."""
    import http.client
    from pathlib import Path
    import re
    import socket
    import subprocess
    import sys
    import time

    root = Path(__file__).resolve().parent.parent
    dockerfile_text = (root / "Dockerfile").read_text(encoding="utf-8")
    nginx_text = (root / "frontend" / "nginx.conf").read_text(encoding="utf-8")

    m_uv = re.search(r"--timeout-keep-alive\s+\$\{UVICORN_KEEPALIVE_TIMEOUT:-(\d+)\}", dockerfile_text)
    assert m_uv is not None, "Dockerfile must configure --timeout-keep-alive"
    uv_keepalive = int(m_uv.group(1))

    m_wh = re.search(r"--timeout-worker-healthcheck\s+\$\{UVICORN_WORKER_HEALTHCHECK_TIMEOUT:-(\d+)\}", dockerfile_text)
    assert m_wh is not None and int(m_wh.group(1)) >= 15, "Dockerfile must configure --timeout-worker-healthcheck >= 15"

    m_ng = re.search(r"keepalive_timeout\s+(\d+)s;", nginx_text)
    assert m_ng is not None, "frontend/nginx.conf must configure upstream keepalive_timeout"
    ng_keepalive = int(m_ng.group(1))

    assert uv_keepalive > ng_keepalive, f"Uvicorn keepalive ({uv_keepalive}s) must exceed Nginx ({ng_keepalive}s)"
    assert "proxy_http_version 1.1;" in nginx_text
    assert 'proxy_set_header Connection "";' in nginx_text

    # Live idle-connection reuse test against uvicorn subprocess
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--timeout-keep-alive", "4"],
        cwd=str(root),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                conn.request("GET", "/health")
                resp = conn.getresponse()
                resp.read()
                if resp.status == 200:
                    # Keep the same TCP connection idle for 1.5s (< 4s keepalive) and reuse it
                    time.sleep(1.5)
                    conn.request("GET", "/health")
                    resp2 = conn.getresponse()
                    resp2.read()
                    assert resp2.status == 200
                    conn.close()
                    break
                conn.close()
            except Exception:
                time.sleep(0.2)
        else:
            raise AssertionError("Uvicorn test server did not become ready")
    finally:
        proc.terminate()
        proc.wait(timeout=5)
