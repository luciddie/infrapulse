"""Comprehensive tests for InfraPulse v2.0.0 Phase 2: MikroTik Collector & Phase 1 hardening."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

import httpx
import paramiko
import pytest
from fastapi.testclient import TestClient
from uuid import uuid4
from sqlalchemy import select

from agent.windows_agent import (
    load_local_credentials,
    execute_collector_job,
)
from app.config import settings
from app.database import SessionLocal
from app.integrations.mikrotik import (
    MikroTikConnector,
    ROUTEROS_READONLY_SECTIONS,
    _PinnedHostKeyPolicy,
    is_safe_readonly_command,
    is_safe_rest_path,
    parse_routeros_output,
    redact_secrets,
)
from app.integrations.sdk import IntegrationError, get_connector
from app.main import app
from app.models.device import Device
from app.models.device_ip_history import DeviceIpHistory
from app.models.integration_sdk import IntegrationCollectionRun, IntegrationConnection
from app.models.monitoring_policy import MonitoringPolicy
from app.models.network_agent import AgentJob, IntegrationSnapshot, NetworkAgent
from app.repositories import network_agents as agent_repo
from app.services.monitoring_scheduler import AgentMonitoringScheduler
from app.services.credentials import (
    decrypt_credentials,
    encrypt_credentials,
    rotate_encrypted_credentials,
)
from app.services.mikrotik_correlation import correlate_mikrotik_observations


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _headers():
    return {"X-API-Key": settings.api_key.get_secret_value()} if settings.api_key else {}


def _create_agent(db, *, name="mikrotik-test-agent", token="tok-mikrotik-123"):
    agent = NetworkAgent(
        name=name,
        agent_uid=uuid4(),
        token_hash=agent_repo.hash_agent_token(token),
        status="online",
        capabilities_json={"ping_batch": True, "collector_collect": True, "scan_cidr": True},
        allowed_cidrs="127.0.0.1/32,192.168.0.0/20",
        last_heartbeat_at=datetime.now(timezone.utc),
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent, token


def test_routeros_parser_terse_and_key_value():
    terse = (
        ' 0 R name="ether1" type="ether" mac-address=AA:BB:CC:DD:EE:01 mtu=1500 comment="uplink port"\n'
        ' 1   name="vlan10" type="vlan" vlan-id=10 interface="ether1"\n'
        "invalid_line_without_equals\n"
    )
    rows = parse_routeros_output(terse)
    assert len(rows) == 2
    assert rows[0]["name"] == "ether1"
    assert rows[0]["mac-address"] == "AA:BB:CC:DD:EE:01"
    assert rows[0]["comment"] == "uplink port"
    assert "R" in rows[0].get("flags", "")
    assert rows[1]["vlan-id"] == "10"

    kv = "version: 7.14.2 (stable)\nboard-name: CCR2004-1G-12S+2XS\ncpu-load: 8%\n"
    kv_rows = parse_routeros_output(kv)
    assert len(kv_rows) == 1
    assert kv_rows[0]["version"] == "7.14.2 (stable)"
    assert kv_rows[0]["board-name"] == "CCR2004-1G-12S+2XS"


def test_readonly_command_allowlist_and_secret_redaction():
    assert is_safe_readonly_command(ROUTEROS_READONLY_SECTIONS["interfaces"]["ssh"]) is True
    assert is_safe_readonly_command("/system/reboot") is False
    assert is_safe_readonly_command("/interface/print; /user/add name=evil") is False
    assert is_safe_rest_path("/rest/ip/dhcp-server/lease") is True
    assert is_safe_rest_path("/rest/system/reboot") is False

    redacted = redact_secrets(
        "auth failed with pass=SuperSecret123! token=Tok999",
        {"password": "SuperSecret123!", "token": "Tok999"},
    )
    assert "SuperSecret123!" not in redacted
    assert "Tok999" not in redacted
    assert "***REDACTED***" in redacted


def test_mikrotik_rest_mock_success_and_auth_failure(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") == "Basic YmFkOmJhZA==":
            return httpx.Response(401, json={"error": 401, "message": "Unauthorized"})
        path = request.url.path
        if path == "/rest/system/identity":
            return httpx.Response(200, json={"name": "Cosmos-CCR2004"})
        if path == "/rest/system/resource":
            return httpx.Response(200, json={"version": "7.14", "board-name": "CCR2004", "cpu-load": "4"})
        if path == "/rest/ip/dhcp-server/lease":
            return httpx.Response(
                200,
                json=[{"address": "192.168.1.50", "mac-address": "00:11:22:33:44:55", "host-name": "ap-101"}],
            )
        if path == "/rest/ip/arp":
            return httpx.Response(
                200,
                json=[{"address": "192.168.1.50", "mac-address": "00:11:22:33:44:55", "interface": "bridge"}],
            )
        return httpx.Response(200, json=[])

    transport = httpx.MockTransport(handler)
    orig_client = httpx.Client

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr("app.integrations.mikrotik.httpx.Client", patched_client)
    connector = get_connector("mikrotik")
    assert isinstance(connector, MikroTikConnector)

    res = connector.collect_readonly(
        host="192.168.1.1",
        config={"transport": "rest_api", "scheme": "https", "port": 443},
        credentials={"username": "readonly", "password": "good"},
    )
    assert res.ok is True
    kinds = {obs.kind for obs in res.observations}
    assert {"system_identity", "system_resource", "dhcp_lease", "arp_entry"} <= kinds

    bad_res = connector.collect_readonly(
        host="192.168.1.1",
        config={"transport": "rest_api", "scheme": "https", "port": 443},
        credentials={"username": "bad", "password": "bad"},
    )
    assert bad_res.ok is False
    assert bad_res.error is not None
    assert bad_res.error.code == "auth_failed"


def test_mikrotik_ssh_mock_and_host_key_pinning(monkeypatch):
    key = paramiko.RSAKey.generate(2048)
    expected_fp = "SHA256:" + base64_sha256(key.asbytes())
    policy = _PinnedHostKeyPolicy(expected_fp)
    policy.missing_host_key(None, "192.168.1.1", key)

    wrong_policy = _PinnedHostKeyPolicy("SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    with pytest.raises(paramiko.SSHException):
        wrong_policy.missing_host_key(None, "192.168.1.1", key)

    class FakeChannelStdout:
        def __init__(self, text: str):
            self._text = text

        def read(self, _n: int = -1) -> bytes:
            return self._text.encode("utf-8")

    class FakeSSHClient:
        def set_missing_host_key_policy(self, _p):
            pass

        def load_system_host_keys(self):
            pass

        def connect(self, **_kw):
            pass

        def exec_command(self, command: str, timeout: int = 10):
            assert is_safe_readonly_command(command)
            if "identity" in command:
                return None, FakeChannelStdout("name: CCR-SSH\n"), FakeChannelStdout("")
            if "dhcp-server/lease" in command:
                return None, FakeChannelStdout(' 0 address=192.168.2.10 mac-address=AA:11:22:33:44:55 host-name="fanvil-201"\n'), FakeChannelStdout("")
            return None, FakeChannelStdout(""), FakeChannelStdout("")

        def close(self):
            pass

    monkeypatch.setattr("app.integrations.mikrotik.paramiko.SSHClient", FakeSSHClient)
    connector = MikroTikConnector()
    res = connector.collect_readonly(
        host="192.168.1.1",
        config={"transport": "ssh", "port": 22, "ssh_host_key_sha256": expected_fp},
        credentials={"username": "readonly", "password": "secret"},
    )
    assert res.ok is True
    assert any(obs.kind == "dhcp_lease" for obs in res.observations)


def base64_sha256(raw: bytes) -> str:
    import base64
    import hashlib

    return base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii").rstrip("=")


def test_multifernet_key_rotation(monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "integration_encryption_key", SecretStr("old-primary-key"))
    monkeypatch.setattr(settings, "integration_encryption_previous_keys", None)
    old_token = encrypt_credentials({"username": "ro", "password": "pw1"})
    assert old_token is not None

    monkeypatch.setattr(settings, "integration_encryption_key", SecretStr("new-primary-key"))
    monkeypatch.setattr(settings, "integration_encryption_previous_keys", SecretStr("old-primary-key"))
    assert decrypt_credentials(old_token) == {"username": "ro", "password": "pw1"}

    rotated = rotate_encrypted_credentials(old_token)
    assert rotated is not None
    assert rotated != old_token

    monkeypatch.setattr(settings, "integration_encryption_previous_keys", None)
    assert decrypt_credentials(rotated) == {"username": "ro", "password": "pw1"}
    assert decrypt_credentials(old_token) == {}


def test_correlate_mikrotik_observations_preserves_manual_metadata_and_detects_mismatches():
    with SessionLocal() as db:
        existing = Device(
            ip_address="192.168.1.50",
            mac_address="00:11:22:33:44:55",
            hostname="Manual-AP-Name",
            vendor="Cudy",
            category="Access Point",
            status="online",
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)

        observations = [
            {
                "kind": "arp_entry",
                "data": {"address": "192.168.1.55", "mac-address": "00:11:22:33:44:55", "interface": "bridge"},
            },
            {
                "kind": "arp_entry",
                "data": {"address": "192.168.1.99", "mac-address": "11:22:33:44:55:66"},
            },
            {
                "kind": "arp_entry",
                "data": {"address": "192.168.1.99", "mac-address": "22:33:44:55:66:77"},
            },
            {
                "kind": "dhcp_lease",
                "data": {"address": "192.168.1.55", "mac-address": "00:11:22:33:44:55", "host-name": "dhcp-ap-55"},
            },
            {
                "kind": "vlan",
                "data": {"name": "vlan-guest", "vlan-id": "20", "interface": "ether1"},
            },
            {
                "kind": "bridge_host",
                "data": {"mac-address": "00:11:22:33:44:55", "vid": "30", "interface": "ether2"},
            },
            {
                "kind": "hotspot_host",
                "data": {"address": "192.168.2.200", "mac-address": "AA:BB:CC:11:22:33"},
            },
        ]

        summary = correlate_mikrotik_observations(
            db, observations, source_host="192.168.1.1", management_cidr="192.168.0.0/20"
        )
        db.commit()

        db.refresh(existing)
        assert existing.ip_address == "192.168.1.55"
        assert existing.hostname == "Manual-AP-Name"
        assert existing.category == "Access Point"
        assert existing.vendor == "Cudy"

        history = list(db.scalars(select(DeviceIpHistory).where(DeviceIpHistory.device_id == existing.id)))
        assert len(history) == 1
        assert history[0].ip_address == "192.168.1.55"
        assert history[0].is_current is True

        assert summary["correlation"]["ip_changes"] == 1
        finding_types = {f["kind"] for f in summary["segmentation_findings"]}
        assert "conflicting_mac_ip_evidence" in finding_types
        assert "vlan_configuration_mismatch" in finding_types
        assert "unexpected_management_network_client" in finding_types

        snap = db.get(IntegrationSnapshot, "mikrotik_latest")
        assert snap is not None
        assert summary["vlans"]["configured"] == ["20"]
        assert summary["vlans"]["observed"] == ["30"]

        empty_summary = correlate_mikrotik_observations(
            db, [], source_host="192.168.1.1", management_cidr="192.168.0.0/20"
        )
        assert any(f["kind"] == "missing_observations" for f in empty_summary["segmentation_findings"])


def test_collector_collect_job_delegation_and_lease_fencing(client, tmp_path, monkeypatch):
    creds_file = tmp_path / "agent_creds.json"
    creds_file.write_text(
        json.dumps({"mikrotik-lab": {"username": "ro", "password": "pw"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("INFRAPULSE_AGENT_CREDENTIALS_FILE", str(creds_file))
    loaded = load_local_credentials("mikrotik-lab")
    assert loaded["username"] == "ro"

    with SessionLocal() as db:
        agent, token = _create_agent(db, name="agent-collector", token="tok-coll-1")
        agent_id = agent.id

    conn_res = client.post(
        "/api/integration-sdk/connections",
        headers=_headers(),
        json={
            "name": "Lab MikroTik",
            "vendor": "mikrotik",
            "host": "127.0.0.1",
            "port": 443,
            "protocol": "rest",
            "config": {"transport": "rest_api", "credential_ref": "mikrotik-lab"},
            "credentials": {"username": "secret", "password": "never-sent-to-agent"},
        },
    )
    assert conn_res.status_code == 201
    conn_id = conn_res.json()["connection"]["id"]

    collect_res = client.post(
        f"/api/integration-sdk/connections/{conn_id}/collect",
        headers=_headers(),
        json={"agent_id": agent_id},
    )
    assert collect_res.status_code == 200
    body = collect_res.json()
    assert body["run"]["status"] == "queued"
    job_uid = body["job"]["job_uid"]

    claim_res = client.post(
        "/api/agent-runtime/jobs/claim",
        headers={"X-Agent-Token": token},
        json={"agent_name": "agent-collector"},
    )
    assert claim_res.status_code == 200
    claimed = claim_res.json()["job"]
    assert claimed["job_type"] == "collector_collect"
    assert "never-sent-to-agent" not in json.dumps(claimed)
    assert claimed["collector_spec"]["credential_ref"] == "mikrotik-lab"

    bad_submit = client.post(
        f"/api/agent-runtime/jobs/{job_uid}/collector-results",
        headers={"X-Agent-Token": token},
        json={"lease_token": "wrong-lease-token", "success": True, "observations": []},
    )
    assert bad_submit.status_code == 409

    good_submit = client.post(
        f"/api/agent-runtime/jobs/{job_uid}/collector-results",
        headers={"X-Agent-Token": token},
        json={
            "lease_token": claimed["lease_token"],
            "success": True,
            "partial": False,
            "observations": [
                {
                    "kind": "system_identity",
                    "source_vendor": "mikrotik",
                    "source_host": "127.0.0.1",
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "data": {"name": "Lab-CCR"},
                    "provenance": {"transport": "rest"},
                },
                {
                    "kind": "dhcp_lease",
                    "source_vendor": "mikrotik",
                    "source_host": "127.0.0.1",
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "data": {"address": "192.168.10.20", "mac-address": "DE:AD:BE:EF:00:01", "host-name": "lab-tv"},
                    "provenance": {"transport": "rest"},
                },
            ],
        },
    )
    assert good_submit.status_code == 200
    assert good_submit.json()["job"]["status"] == "completed"

    latest = client.get("/api/integration-sdk/mikrotik/latest", headers=_headers())
    assert latest.status_code == 200
    assert latest.json()["snapshot"]["counts"]["dhcp_lease"] == 1


def test_lease_heartbeat_does_not_extend_absolute_execution_timeout():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        agent, _ = _create_agent(db, name="agent-timeout", token="tok-timeout-1")
        job = AgentJob(
            job_uid=uuid4(),
            job_type="ping_batch",
            target_cidr="127.0.0.1/32",
            agent_id=agent.id,
            status="running",
            attempt_count=1,
            max_attempts=2,
            execution_timeout=30,
            started_at=now - timedelta(seconds=60),
            last_progress_at=now - timedelta(seconds=1),
            lease_expires_at=now + timedelta(seconds=30),
            lease_token=uuid4(),
        )
        db.add(job)
        db.commit()

        recovered = agent_repo.recover_expired_jobs(db)
        db.commit()
        assert recovered == 1
        db.refresh(job)
        assert job.status == "queued"
        assert job.failure_reason == "execution_timeout"


def test_overlapping_monitoring_policies_deduplicate_pending_jobs():
    with SessionLocal() as db:
        agent, _ = _create_agent(db, name="agent-dedup", token="tok-dedup-1")
        dev = Device(ip_address="127.0.0.1", hostname="loopback-target", status="online")
        db.add(dev)
        db.commit()
        db.refresh(dev)

        p1 = MonitoringPolicy(
            name="Policy A",
            enabled=True,
            paused=False,
            interval_seconds=30,
            priority=10,
            device_ids_json=[dev.id],
            agent_id=agent.id,
        )
        p2 = MonitoringPolicy(
            name="Policy B",
            enabled=True,
            paused=False,
            interval_seconds=30,
            priority=20,
            device_ids_json=[dev.id],
            agent_id=agent.id,
        )
        db.add_all([p1, p2])
        db.commit()

    sched = AgentMonitoringScheduler()
    tick_res = sched.try_leader_tick()
    assert tick_res is not None
    assert tick_res["enqueued_jobs"] == 1
    with SessionLocal() as db:
        jobs = list(db.scalars(select(AgentJob).where(AgentJob.job_type == "ping_batch")))
        assert len(jobs) == 1


def test_live_isolated_agent_monitoring_and_collector_cycle(tmp_path):
    """Spawns a real local uvicorn backend, mock RouterOS REST server, and real WindowsAgent subprocess."""
    class MockRouterOSHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/rest/system/identity":
                body = json.dumps({"name": "Isolated-MikroTik"}).encode("utf-8")
            elif self.path == "/rest/ip/dhcp-server/lease":
                body = json.dumps([{"address": "192.168.88.10", "mac-address": "AA:BB:CC:DD:EE:10"}]).encode("utf-8")
            else:
                body = b"[]"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    ros_server = ThreadingHTTPServer(("127.0.0.1", 0), MockRouterOSHandler)
    ros_port = ros_server.server_address[1]
    ros_thread = threading.Thread(target=ros_server.serve_forever, daemon=True)
    ros_thread.start()

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        api_port = s.getsockname()[1]

    with SessionLocal() as db:
        agent, token = _create_agent(db, name="live-isolated-agent", token="tok-live-iso-1")
        dev = Device(ip_address="127.0.0.1", hostname="local-monitor-target", status="unknown")
        db.add(dev)
        db.flush()
        policy = MonitoringPolicy(
            name="Isolated Loopback Policy",
            enabled=True,
            paused=False,
            interval_seconds=30,
            priority=50,
            device_ids_json=[dev.id],
            agent_id=agent.id,
        )
        conn = IntegrationConnection(
            name="Isolated Mock RouterOS",
            vendor="mikrotik",
            host="127.0.0.1",
            port=ros_port,
            protocol="rest",
            enabled=True,
            config_json={
                "transport": "rest_api",
                "scheme": "http",
                "allow_insecure_http": True,
                "credential_ref": "iso-ros",
            },
        )
        db.add_all([policy, conn])
        db.commit()
        conn_id = conn.id
        agent_id = agent.id

    tick_res = AgentMonitoringScheduler().try_leader_tick()
    assert tick_res is not None
    assert tick_res["enqueued_jobs"] == 1

    creds_file = tmp_path / "iso_creds.json"
    creds_file.write_text(json.dumps({"iso-ros": {"username": "ro", "password": "ro"}}), encoding="utf-8")

    env = os.environ.copy()
    env["DB_NAME"] = "infrapulse_test"
    env["API_AUTH_ENABLED"] = "false"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        base_url = f"http://127.0.0.1:{api_port}"
        for _ in range(40):
            try:
                if httpx.get(f"{base_url}/health", timeout=1.0).status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            pytest.fail("Isolated uvicorn server did not become healthy")

        # Enqueue collector_collect via API (ping_batch already queued by scheduler tick)
        r = httpx.post(f"{base_url}/api/integration-sdk/connections/{conn_id}/collect", json={"agent_id": agent_id}, timeout=5.0)
        assert r.status_code == 200

        # Run real windows_agent.py twice (--once) to execute both queued jobs
        agent_env = env.copy()
        agent_env["INFRAPULSE_AGENT_CREDENTIALS_FILE"] = str(creds_file)
        for _ in range(2):
            res = subprocess.run(
                [
                    sys.executable,
                    "agent/windows_agent.py",
                    "--server",
                    base_url,
                    "--token",
                    token,
                    "--once",
                ],
                env=agent_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert res.returncode == 0, res.stderr

        with SessionLocal() as db:
            jobs = list(db.scalars(select(AgentJob).where(AgentJob.agent_id == agent_id)))
            assert len(jobs) == 2
            assert all(j.status == "completed" for j in jobs)
            snap = db.get(IntegrationSnapshot, "mikrotik_latest")
            assert snap is not None
            assert snap.payload_json["counts"]["dhcp_lease"] == 1
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        ros_server.shutdown()
        ros_server.server_close()
