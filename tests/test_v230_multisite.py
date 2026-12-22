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
