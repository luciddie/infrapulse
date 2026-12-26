"""Tests for v2.2.0 Stage 6: RBAC (admin, operator, viewer), user management, and audit."""

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.incident import Incident


def _setup_admin(client: TestClient) -> str:
    st = client.get("/api/auth/status").json()
    res = client.post(
        "/api/auth/setup",
        headers={"X-CSRF-Token": st["csrf_token"]},
        json={
            "username": "rootadmin",
            "password": "AdminPassword123!",
            "setup_token": "test-bootstrap-setup-token-24chars",
        },
    )
    assert res.status_code == 201
    return res.json()["csrf_token"]


def test_rbac_admin_operator_viewer_enforcement_and_audit(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "auth_bootstrap_token", SecretStr("test-bootstrap-setup-token-24chars"))

    with SessionLocal() as db:
        dev = Device(ip_address="192.0.2.80", hostname="rbac-dev", status="offline")
        db.add(dev)
        db.flush()
        inc = Incident(device_id=dev.id, status="open", severity="warning", reason="RBAC test")
        db.add(inc)
        db.commit()
        inc_id = inc.id

    with TestClient(app) as admin_client:
        admin_csrf = _setup_admin(admin_client)

        # Create operator and viewer
        op_res = admin_client.post(
            "/api/users",
            headers={"X-CSRF-Token": admin_csrf},
            json={"username": "nocop", "password": "OperatorPassword123!", "role": "operator", "site_scoped": False},
        )
        assert op_res.status_code == 201
        vw_res = admin_client.post(
            "/api/users",
            headers={"X-CSRF-Token": admin_csrf},
            json={"username": "auditor", "password": "ViewerPassword123!", "role": "viewer"},
        )
        assert vw_res.status_code == 201

        # Cannot demote last active admin
        users = admin_client.get("/api/users").json()["users"]
        admin_id = next(u["id"] for u in users if u["username"] == "rootadmin")
        demote_res = admin_client.patch(
            f"/api/users/{admin_id}",
            headers={"X-CSRF-Token": admin_csrf},
            json={"role": "operator"},
        )
        assert demote_res.status_code == 409

        # Audit log contains rbac_user_created
        audit = admin_client.get("/api/users/audit").json()
        assert any(e["event_type"] == "rbac_user_created" for e in audit["entries"])

    # Operator: can acknowledge incident, CANNOT manage users
    with TestClient(app) as op_client:
        pre = op_client.get("/api/auth/status").json()["csrf_token"]
        login = op_client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": pre},
            json={"username": "nocop", "password": "OperatorPassword123!"},
        )
        assert login.status_code == 200
        op_csrf = login.json()["csrf_token"]

        assert op_client.get("/api/users").status_code == 403
        ack = op_client.post(
            f"/api/incidents/{inc_id}/acknowledge",
            headers={"X-CSRF-Token": op_csrf},
            json={"note": "Operator ack"},
        )
        assert ack.status_code == 200
        assert ack.json()["incident"]["acknowledged_by"] == "nocop"

    # Viewer: can read devices & SLA, CANNOT mutate incidents/policies/users
    with TestClient(app) as vw_client:
        pre = vw_client.get("/api/auth/status").json()["csrf_token"]
        login = vw_client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": pre},
            json={"username": "auditor", "password": "ViewerPassword123!"},
        )
        assert login.status_code == 200
        vw_csrf = login.json()["csrf_token"]

        assert vw_client.get("/api/devices").status_code == 200
        assert vw_client.get("/api/analytics/sla").status_code == 200
        assert vw_client.get("/api/users").status_code == 403

        deny_ack = vw_client.post(
            f"/api/incidents/{inc_id}/acknowledge",
            headers={"X-CSRF-Token": vw_csrf},
            json={"note": "Should fail"},
        )
        assert deny_ack.status_code == 403
