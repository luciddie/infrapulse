"""Tests for v2.2.0 Stage 5: Integration Center schedules, diagnostics, credentials, and mock mode."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.main import app
from app.models.network_agent import IntegrationSnapshot


def test_integration_center_mock_mode_schedule_diagnose_and_credentials():
    client = TestClient(app)

    for vendor, host in (("mikrotik", "192.0.2.1"), ("origo", "192.0.2.2"), ("cudy", "192.0.2.3")):
        c_res = client.post(
            "/api/integration-sdk/connections",
            json={
                "name": f"Lab-{vendor}-Mock",
                "vendor": vendor,
                "host": host,
                "mock_mode": True,
                "schedule_interval_seconds": 300,
                "credentials": {"username": "ro", "password": "secret-password-value"},
            },
        )
        assert c_res.status_code == 201
        conn = c_res.json()["connection"]
        conn_id = conn["id"]
        assert conn["mock_mode"] is True
        assert conn["schedule_interval_seconds"] == 300
        assert conn["next_run_at"] is not None
        assert conn["has_credentials"] is True
        assert "secret-password-value" not in c_res.text

        # Validate in mock mode
        v_res = client.post(f"/api/integration-sdk/connections/{conn_id}/validate")
        assert v_res.status_code == 200
        assert v_res.json()["valid"] is True

        # Diagnose
        d_res = client.post(f"/api/integration-sdk/connections/{conn_id}/diagnose")
        assert d_res.status_code == 200
        assert d_res.json()["healthy"] is True

        # Collect in mock mode
        col_res = client.post(f"/api/integration-sdk/connections/{conn_id}/collect", json={})
        assert col_res.status_code == 200
        assert col_res.json()["run"]["status"] == "completed"
        assert col_res.json()["run"]["observations_count"] >= 2

        # A mock collection must never queue work on a real network agent.
        delegated = client.post(
            f"/api/integration-sdk/connections/{conn_id}/collect", json={"agent_id": 1}
        )
        assert delegated.status_code == 409

        # Synthetic observations belong to the run history, not live topology.
        with SessionLocal() as db:
            assert db.scalars(select(IntegrationSnapshot)).first() is None

        # Update schedule & rotate credentials
        p_res = client.patch(
            f"/api/integration-sdk/connections/{conn_id}",
            json={"schedule_interval_seconds": 600, "credentials": {"password": "rotated-secret"}},
        )
        assert p_res.status_code == 200
        assert p_res.json()["connection"]["schedule_interval_seconds"] == 600
        assert "rotated-secret" not in p_res.text

        # Delete connection
        del_res = client.delete(f"/api/integration-sdk/connections/{conn_id}")
        assert del_res.status_code == 200
