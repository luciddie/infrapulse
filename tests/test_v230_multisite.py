"""Phase 1A Multi-Site Architecture & site-scoped RBAC tests."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.auth import User
from app.models.device import Device
from app.models.incident import Incident
from app.models.monitoring_policy import MonitoringPolicy
from app.models.network_agent import NetworkAgent
from app.models.site import Site
from app.repositories.devices import upsert_device
from app.repositories.network_agents import create_agent
from app.services.auth import hash_password
from app.services.monitoring_scheduler import resolve_policy_devices

client = TestClient(app)


def _setup_admin_and_sites():
    with SessionLocal.begin() as db:
        admin = User(
            username="msadmin",
            display_name="Multi-Site Admin",
            password_hash=hash_password("AdminPass123!"),
            role="admin",
            is_active=True,
        )
        op_a = User(
            username="operator_a",
            display_name="Operator A",
            password_hash=hash_password("OperAPass123!"),
            role="operator",
            is_active=True,
        )
        db.add_all([admin, op_a])
        db.flush()

        site_a = Site(code="site-alpha", name="Site Alpha", cidr_blocks=["192.0.2.0/24"])
        site_b = Site(code="site-beta", name="Site Beta", cidr_blocks=["192.0.2.0/24"])
        db.add_all([site_a, site_b])
        db.flush()

        dev_a = upsert_device(
            db,
            {"ip": "192.0.2.10", "site_id": site_a.id, "site": site_a.name, "hostname": "alpha-sw-1"},
        )
        dev_b = upsert_device(
            db,
            {"ip": "192.0.2.10", "site_id": site_b.id, "site": site_b.name, "hostname": "beta-sw-1"},
        )
        db.add(Incident(device_id=dev_a.id, site_id=site_a.id, status="open", severity="warning", reason="Alpha test"))
        db.add(Incident(device_id=dev_b.id, site_id=site_b.id, status="open", severity="critical", reason="Beta test"))
        db.flush()
        return {
            "op_a_id": op_a.id,
            "site_a_id": site_a.id,
            "site_b_id": site_b.id,
            "dev_a_id": dev_a.id,
            "dev_b_id": dev_b.id,
        }


def test_overlapping_ip_across_sites_and_legacy_agent_compatibility():
    ids = _setup_admin_and_sites()
    with SessionLocal.begin() as db:
        devs = list(db.scalars(select(Device).where(Device.ip_address == "192.0.2.10").order_by(Device.id)).all())
        assert len(devs) == 2
        assert {d.site_id for d in devs} == {ids["site_a_id"], ids["site_b_id"]}

        # Legacy agent without site_id still works alongside site-bound agent
        legacy_agent, _ = create_agent(db, name="legacy-agent", allowed_cidrs="192.0.2.0/24")
        site_a_agent, _ = create_agent(db, name="alpha-agent", allowed_cidrs="192.0.2.0/24", site_id=ids["site_a_id"])
        assert legacy_agent.site_id is None
        assert site_a_agent.site_id == ids["site_a_id"]

        # Background monitoring policy scoped to Site A never selects Site B devices
        policy = MonitoringPolicy(
            name="Alpha Policy",
            agent_id=site_a_agent.id,
            site_id=ids["site_a_id"],
            device_ids_json=[ids["dev_a_id"], ids["dev_b_id"]],
        )
        db.add(policy)
        db.flush()
        selected = resolve_policy_devices(db, policy)
        assert [d.id for d in selected] == [ids["dev_a_id"]]


def test_site_scoped_rbac_isolation_across_api_and_export(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", None)
    ids = _setup_admin_and_sites()

    # Admin assigns operator_a exclusively to Site A
    c_admin = TestClient(app)
    csrf_pre_admin = c_admin.get("/api/auth/status").json()["csrf_token"]
    r_login = c_admin.post(
        "/api/auth/login",
        json={"username": "msadmin", "password": "AdminPass123!"},
        headers={"X-CSRF-Token": csrf_pre_admin},
    )
    assert r_login.status_code == 200
    csrf_admin = r_login.json()["csrf_token"]
    r_scope = c_admin.put(
        f"/api/users/{ids['op_a_id']}/site-scopes",
        json={"site_ids": [ids["site_a_id"]]},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert r_scope.status_code == 200
    assert r_scope.json()["site_ids"] == [ids["site_a_id"]]

    # Admin sees summary of both sites
    r_sum = c_admin.get("/api/sites/summary")
    assert r_sum.status_code == 200
    assert r_sum.json()["total"] == 2

    # Operator A logs in and must see ONLY Site A across devices, export, incidents, SLA, reports, scan
    c_op = TestClient(app)
    csrf_pre_op = c_op.get("/api/auth/status").json()["csrf_token"]
    r_op = c_op.post(
        "/api/auth/login",
        json={"username": "operator_a", "password": "OperAPass123!"},
        headers={"X-CSRF-Token": csrf_pre_op},
    )
    assert r_op.status_code == 200
    csrf_op = r_op.json()["csrf_token"]

    assert [s["id"] for s in c_op.get("/api/sites").json()["sites"]] == [ids["site_a_id"]]
    assert [d["id"] for d in c_op.get("/api/devices").json()["devices"]] == [ids["dev_a_id"]]
    export_json = c_op.get("/api/devices/export?format=json").json()
    assert [d["id"] for d in export_json["devices"]] == [ids["dev_a_id"]]

    # Direct access to Site B resources is strictly forbidden (403)
    assert c_op.get(f"/api/devices?site_id={ids['site_b_id']}").status_code == 403
    assert c_op.get(f"/api/devices/{ids['dev_b_id']}").status_code == 403
    assert c_op.patch(f"/api/devices/{ids['dev_b_id']}", json={"notes": "hijack"}, headers={"X-CSRF-Token": csrf_op}).status_code == 403
    assert c_op.get(f"/api/incidents?site_id={ids['site_b_id']}").status_code == 403
    assert c_op.get(f"/api/analytics/sla?site_id={ids['site_b_id']}").status_code == 403
    assert c_op.get(f"/api/reports/preview?site_id={ids['site_b_id']}").status_code == 403
    assert c_op.post("/api/scan", json={"network": "192.0.2.1/32", "site_id": ids["site_b_id"]}, headers={"X-CSRF-Token": csrf_op}).status_code == 403


def test_rbac_transitions_warm_cache_null_sites_and_reports(monkeypatch):
    """Verify no-scopes -> Site A -> Sites A+B -> Site A -> revoked-last (0 devices) & report filtering."""
    from datetime import datetime, timezone
    from app.models.report_schedule import ReportSchedule
    from app.services.reports import generate_scheduled_report

    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", None)
    ids = _setup_admin_and_sites()

    with SessionLocal.begin() as db:
        viewer = User(
            username="viewer_a",
            display_name="Viewer A",
            password_hash=hash_password("ViewerPass123!"),
            role="viewer",
            is_active=True,
        )
        db.add(viewer)
        dev_null = upsert_device(db, {"ip": "192.0.2.99", "hostname": "unscoped-gw"})
        db.flush()
        sched_a = ReportSchedule(
            name="Alpha Sched",
            report_type="inventory",
            export_format="csv",
            cadence="daily",
            window="24h",
            site_id=ids["site_a_id"],
            enabled=True,
        )
        sched_b = ReportSchedule(
            name="Beta Sched",
            report_type="inventory",
            export_format="csv",
            cadence="daily",
            window="24h",
            site_id=ids["site_b_id"],
            enabled=True,
        )
        db.add_all([sched_a, sched_b])
        db.flush()
        run_a = generate_scheduled_report(db, sched_a, datetime.now(timezone.utc))
        run_b = generate_scheduled_report(db, sched_b, datetime.now(timezone.utc))
        db.flush()
        assert run_a.row_count == 1
        assert run_b.row_count == 1
        viewer_id = viewer.id
        run_a_id = run_a.id
        run_b_id = run_b.id
        dev_null_id = dev_null.id

    def _login(username: str, password: str) -> tuple[TestClient, str]:
        tc = TestClient(app)
        csrf_pre = tc.get("/api/auth/status").json()["csrf_token"]
        res = tc.post("/api/auth/login", json={"username": username, "password": password}, headers={"X-CSRF-Token": csrf_pre})
        assert res.status_code == 200
        return tc, res.json()["csrf_token"]

    c_admin, csrf_admin = _login("msadmin", "AdminPass123!")
    c_op, csrf_op = _login("operator_a", "OperAPass123!")
    c_view, _ = _login("viewer_a", "ViewerPass123!")

    def _warm():
        for p in ("/api/topology/layers?layer=l2", "/api/analytics/sla?window=24h", "/api/rca/analysis", "/api/reports/preview?window=24h"):
            assert c_admin.get(p).status_code == 200

    transitions = [
        ("no_scopes", [], []),
        ("site_a", [ids["site_a_id"]], [ids["dev_a_id"]]),
        ("sites_a_b", [ids["site_a_id"], ids["site_b_id"]], [ids["dev_a_id"], ids["dev_b_id"]]),
        ("narrow_site_a", [ids["site_a_id"]], [ids["dev_a_id"]]),
        ("revoked_last", [], []),
    ]
    for label, sids, expected_dev_ids in transitions:
        for uid in (ids["op_a_id"], viewer_id):
            assert c_admin.put(
                f"/api/users/{uid}/site-scopes",
                json={"site_ids": sids},
                headers={"X-CSRF-Token": csrf_admin},
            ).status_code == 200
        _warm()

        # Admin always sees all 3 devices (Site A, Site B, site_id=NULL)
        assert len(c_admin.get("/api/devices").json()["devices"]) == 3
        assert c_admin.get("/api/reports/preview?report_type=inventory").json()["summary"]["total_devices"] == 3

        for role_client in (c_op, c_view):
            devs = [d["id"] for d in role_client.get("/api/devices").json()["devices"]]
            assert devs == expected_dev_ids, f"{label}: devices {devs} != {expected_dev_ids}"
            assert dev_null_id not in devs
            rep = role_client.get("/api/reports/preview?report_type=inventory").json()
            assert rep["summary"]["total_devices"] == len(expected_dev_ids), f"{label}: preview summary mismatch"
            assert [r["id"] for r in rep["rows"]] == expected_dev_ids
            sla_rep = role_client.get("/api/reports/preview?report_type=sla&window=24h").json()
            assert sla_rep["summary"]["total_devices"] == len(expected_dev_ids)
            exp_csv = role_client.get("/api/reports/export?report_type=inventory&format=csv").text
            if ids["dev_a_id"] in expected_dev_ids:
                assert "alpha-sw-1" in exp_csv
            else:
                assert "alpha-sw-1" not in exp_csv
            runs_ids = [r["id"] for r in role_client.get("/api/reports/runs").json()["runs"]]
            if ids["site_a_id"] in sids:
                assert run_a_id in runs_ids
                assert role_client.get(f"/api/reports/runs/{run_a_id}/download").status_code == 200
            else:
                assert run_a_id not in runs_ids
                assert role_client.get(f"/api/reports/runs/{run_a_id}/download").status_code == 403
            if ids["site_b_id"] in sids:
                assert run_b_id in runs_ids
            else:
                assert run_b_id not in runs_ids
                assert role_client.get(f"/api/reports/runs/{run_b_id}/download").status_code == 403

    # Site-scoped operator cannot create global (site_id=None) report schedule
    assert c_admin.put(
        f"/api/users/{ids['op_a_id']}/site-scopes",
        json={"site_ids": [ids["site_a_id"]]},
        headers={"X-CSRF-Token": csrf_admin},
    ).status_code == 200
    assert c_op.post(
        "/api/reports/schedules",
        json={"name": "Forbidden Global Sched", "report_type": "inventory", "export_format": "csv", "cadence": "daily", "window": "24h", "site_id": None},
        headers={"X-CSRF-Token": csrf_op},
    ).status_code == 403
    assert c_op.post(
        "/api/reports/schedules",
        json={"name": "Allowed Site A Sched", "report_type": "inventory", "export_format": "csv", "cadence": "daily", "window": "24h", "site_id": ids["site_a_id"]},
        headers={"X-CSRF-Token": csrf_op},
    ).status_code == 201

    # Explicit global_access=True grants operator full visibility including site_id=NULL
    assert c_admin.put(
        f"/api/users/{ids['op_a_id']}/site-scopes",
        json={"global_access": True},
        headers={"X-CSRF-Token": csrf_admin},
    ).status_code == 200
    assert len(c_op.get("/api/devices").json()["devices"]) == 3
    assert c_op.get("/api/reports/preview?report_type=inventory").json()["summary"]["total_devices"] == 3
