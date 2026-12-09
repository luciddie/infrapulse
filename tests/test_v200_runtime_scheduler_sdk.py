"""Regression tests for v2.0.0 Reliable Agent Runtime, Monitoring Scheduler, and Integration SDK."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.integration_sdk import IntegrationConnection
from app.models.maintenance import MaintenanceTarget, MaintenanceWindow
from app.models.network_agent import AgentJob
from app.repositories import network_agents as agent_repo
from app.services.monitoring_scheduler import (
    agent_monitoring_scheduler,
    compute_monitoring_freshness,
    run_scheduler_tick,
)


def test_job_47_regression_timeouts_backoff_and_terminal_failed(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.0.2.0/24")

    with TestClient(app) as client:
        ag = client.post(
            "/api/agents",
            json={"name": "v200-agent", "allowed_cidrs": "192.0.2.0/24", "platform": "windows"},
        )
        assert ag.status_code == 201
        token = ag.json()["token"]
        agent_id = ag.json()["agent"]["id"]

        # Individual per-type timeouts: ping_batch=45s vs scan_segmented=900s
        ping_job = client.post(
            "/api/agents/jobs",
            json={"agent_id": agent_id, "job_type": "ping_batch", "target_cidr": "192.0.2.47/32", "max_attempts": 2},
        )
        assert ping_job.status_code == 201
        assert ping_job.json()["job"]["execution_timeout"] == 45

        scan_job = client.post(
            "/api/agents/jobs",
            json={"agent_id": agent_id, "job_type": "scan_segmented", "target_cidr": "192.0.2.0/24"},
        )
        assert scan_job.status_code == 201
        assert scan_job.json()["job"]["execution_timeout"] == 900

        # Cancel scan_job so only ping_job is claimed
        client.post(f"/api/agents/jobs/{scan_job.json()['job']['job_uid']}/cancel")

        # Attempt 1 claimed
        c1 = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token})
        j1 = c1.json()["job"]
        assert j1["attempt_count"] == 1
        lease1 = j1["lease_token"]

        # Lease heartbeat extends lease_expires_at
        hb = client.post(
            f"/api/agent-runtime/jobs/{j1['job_uid']}/lease-heartbeat",
            headers={"X-Agent-Token": token},
            json={"lease_token": lease1},
        )
        assert hb.status_code == 200

        # Simulate lease expiration (like stuck job #47) -> re-queued with exponential backoff
        with SessionLocal() as db:
            row = agent_repo.get_job_by_uid(db, j1["job_uid"])
            row.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.commit()

        # Immediately claiming does not re-claim before next_retry_at
        early_claim = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token})
        assert early_claim.json()["job"] is None

        with SessionLocal() as db:
            row = agent_repo.get_job_by_uid(db, j1["job_uid"])
            assert row.status == "queued"
            assert row.failure_reason == "lease_expired"
            assert row.next_retry_at is not None
            row.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()

        # Attempt 2 claimed with new lease_token
        c2 = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token})
        j2 = c2.json()["job"]
        assert j2["attempt_count"] == 2
        assert j2["lease_token"] != lease1

        # Late results from Attempt 1 lease rejected with 409 Conflict
        late = client.post(
            f"/api/agent-runtime/jobs/{j1['job_uid']}/results",
            headers={"X-Agent-Token": token},
            json={"lease_token": lease1, "status": "completed", "hosts": []},
        )
        assert late.status_code == 409

        # Second expiration reaches max_attempts=2 -> terminal 'failed' (no infinite re-claim!)
        with SessionLocal() as db:
            row = agent_repo.get_job_by_uid(db, j1["job_uid"])
            row.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.commit()

        c3 = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token})
        assert c3.json()["job"] is None

        with SessionLocal() as db:
            row = agent_repo.get_job_by_uid(db, j1["job_uid"])
            assert row.status == "failed"
            assert row.failure_reason == "max_attempts_exceeded"
            assert row.lease_token is None


def test_automatic_scheduler_three_cycles_and_freshness(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.0.2.0/24")

    with SessionLocal() as db:
        d1 = Device(ip_address="192.0.2.10", hostname="pilot-1", status="unknown")
        d2 = Device(ip_address="192.0.2.11", hostname="pilot-2", status="unknown")
        d_maint = Device(ip_address="192.0.2.12", hostname="pilot-maint", status="unknown")
        db.add_all([d1, d2, d_maint])
        db.flush()
        now = datetime.now(timezone.utc)
        mw = MaintenanceWindow(
            window_uid="00000000-0000-0000-0000-000000000099",
            created_at=now - timedelta(minutes=5),
            starts_at=now - timedelta(minutes=2),
            ends_at=now + timedelta(hours=1),
            reason="Test maintenance",
            target_type="device",
        )
        db.add(mw)
        db.flush()
        db.add(MaintenanceTarget(window_uid=mw.window_uid, device_uid=d_maint.device_uid))
        db.commit()
        dev_ids = [d1.id, d2.id, d_maint.id]

    with TestClient(app) as client:
        ag = client.post(
            "/api/agents",
            json={"name": "sched-agent", "allowed_cidrs": "192.0.2.0/24", "platform": "windows"},
        )
        token = ag.json()["token"]
        agent_id = ag.json()["agent"]["id"]

        pol = client.post(
            "/api/monitoring-policies",
            json={
                "name": "Pilot 3-cycle policy",
                "agent_id": agent_id,
                "interval_seconds": 15,
                "timeout_seconds": 30,
                "max_concurrent_jobs": 4,
                "device_ids": dev_ids,
            },
        )
        assert pol.status_code == 201
        pol_id = pol.json()["policy"]["id"]

        # While agent is offline, scheduler does NOT enqueue and freshness reports agent_unavailable
        with SessionLocal() as db:
            res_off = run_scheduler_tick(db)
            assert res_off["enqueued_jobs"] == 0
            fresh = compute_monitoring_freshness(db)
            assert any(item["state"] == "agent_unavailable" for item in fresh["devices"])

        # Bring agent online via heartbeat
        hb = client.post(
            "/api/agent-runtime/heartbeat",
            headers={"X-Agent-Token": token},
            json={"hostname": "WIN-SCHED", "platform": "windows", "agent_version": "2.0.0-dev", "interfaces": [], "capabilities": {}},
        )
        assert hb.status_code == 200

        # Execute 3 automatically scheduled monitoring cycles without manually creating jobs
        for cycle in range(3):
            with SessionLocal() as db:
                from app.models.monitoring_policy import MonitoringPolicy
                p = db.get(MonitoringPolicy, pol_id)
                p.next_run_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()

                tick_res = run_scheduler_tick(db)
                # d_maint excluded by maintenance window -> 2 jobs enqueued per cycle
                assert tick_res["enqueued_jobs"] == 2

                # Calling tick again before jobs finish deduplicates (0 new jobs)
                p = db.get(MonitoringPolicy, pol_id)
                p.next_run_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()
                dedup_res = run_scheduler_tick(db)
                assert dedup_res["enqueued_jobs"] == 0

            # Agent claims & completes both scheduled ping_batch jobs
            for _ in range(2):
                claim = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token})
                job = claim.json()["job"]
                assert job is not None
                assert job["policy_id"] == pol_id
                ip = job["target_cidr"].split("/")[0]
                done = client.post(
                    f"/api/agent-runtime/jobs/{job['job_uid']}/results",
                    headers={"X-Agent-Token": token},
                    json={
                        "lease_token": job["lease_token"],
                        "status": "completed",
                        "hosts": [{"ip": ip, "status": "online", "latency_ms": 1.2 + cycle}],
                    },
                )
                assert done.status_code == 200

        with SessionLocal() as db:
            assert db.query(HealthCheck).count() == 6  # 2 devices x 3 automatic cycles
            fresh = compute_monitoring_freshness(db)
            states = {item["ip_address"]: item["state"] for item in fresh["devices"]}
            assert states["192.0.2.10"] == "online"
            assert states["192.0.2.11"] == "online"

        # Pause policy -> freshness reflects monitoring_paused
        pause_res = client.post(f"/api/monitoring-policies/{pol_id}/pause")
        assert pause_res.status_code == 200
        with SessionLocal() as db:
            fresh_paused = compute_monitoring_freshness(db)
            assert all(item["state"] == "monitoring_paused" for item in fresh_paused["devices"])


def test_integration_sdk_encrypted_credentials_and_runs(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.0.2.0/24")

    with TestClient(app) as client:
        create = client.post(
            "/api/integration-sdk/connections",
            json={
                "name": "generic-lab-node",
                "vendor": "generic",
                "host": "192.0.2.50",
                "credentials": {"username": "readonly", "password": "SuperSecretValue123!"},
            },
        )
        assert create.status_code == 201
        conn = create.json()["connection"]
        assert conn["has_credentials"] is True
        assert "SuperSecretValue123!" not in create.text

        with SessionLocal() as db:
            db_conn = db.get(IntegrationConnection, conn["id"])
            assert db_conn.credentials_encrypted is not None
            assert "SuperSecretValue123!" not in db_conn.credentials_encrypted

        val = client.post(f"/api/integration-sdk/connections/{conn['id']}/validate")
        assert val.status_code == 200
        assert val.json()["valid"] is True

        col = client.post(f"/api/integration-sdk/connections/{conn['id']}/collect", json={})
        assert col.status_code == 200
        assert col.json()["run"]["status"] == "completed"
        assert col.json()["run"]["observations_count"] == 1
        assert col.json()["connection"]["freshness"] == "fresh"

        runs = client.get(f"/api/integration-sdk/connections/{conn['id']}/runs")
        assert runs.status_code == 200
        assert len(runs.json()["runs"]) == 1
