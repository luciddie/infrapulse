from fastapi.testclient import TestClient

from agent.windows_agent import (
    build_scan_segments,
    select_physical_interface,
)
from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.network_agent import NetworkAgent
from app.services.interfaces import is_virtual_or_vpn_interface


def test_virtual_and_vpn_interface_filtering():
    assert is_virtual_or_vpn_interface("happ-default-tun", "SocksTunnel Tunnel") is True
    assert is_virtual_or_vpn_interface("vEthernet (WSL (Hyper-V firewall))", "Hyper-V Virtual Ethernet Adapter") is True
    assert is_virtual_or_vpn_interface("vEthernet (Default Switch)", "Hyper-V Virtual Ethernet Adapter") is True
    assert is_virtual_or_vpn_interface("Ethernet 2", "VirtualBox Host-Only Ethernet Adapter") is True
    assert is_virtual_or_vpn_interface("Беспроводная сеть", "Realtek 8852BE Wireless LAN WiFi 6 PCI-E NIC") is False

    interfaces = [
        {
            "name": "happ-default-tun",
            "ip": "10.6.7.1",
            "network": "10.6.7.0/30",
            "status": "Up",
            "physical": False,
            "virtual": True,
            "recommended": False,
        },
        {
            "name": "Беспроводная сеть",
            "ip": "192.168.3.223",
            "network": "192.168.0.0/20",
            "status": "Up",
            "physical": True,
            "virtual": False,
            "recommended": True,
        },
    ]
    selected = select_physical_interface(interfaces, target_cidr="192.168.0.0/20")
    assert selected is not None
    assert selected["ip"] == "192.168.3.223"


def test_segmented_scan_includes_parent_boundary_hosts_and_skips_completed():
    segments = build_scan_segments(
        "192.168.0.0/20",
        segment_prefix=24,
        completed_segments=["192.168.0.0/24"],
    )
    seg_names = [name for name, _ in segments]
    assert "192.168.0.0/24" not in seg_names
    assert "192.168.1.0/24" in seg_names
    assert len(segments) == 15

    # In 192.168.1.0/24 inside 192.168.0.0/20, .0 and .255 are valid host addresses!
    seg1_hosts = dict(segments)["192.168.1.0/24"]
    assert "192.168.1.0" in seg1_hosts
    assert "192.168.1.255" in seg1_hosts
    assert len(seg1_hosts) == 256

    # Last segment 192.168.15.0/24 excludes the /20 broadcast 192.168.15.255
    seg15_hosts = dict(segments)["192.168.15.0/24"]
    assert "192.168.15.0" in seg15_hosts
    assert "192.168.15.255" not in seg15_hosts
    assert len(seg15_hosts) == 255


def test_agent_registration_auth_job_lifecycle_and_cancellation(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "192.168.0.0/20")

    client = TestClient(app)

    # Register agent
    reg = client.post(
        "/api/agents",
        json={"name": "cosmos-win-1", "allowed_cidrs": "192.168.0.0/20"},
    )
    assert reg.status_code == 201
    payload = reg.json()
    token = payload["token"]
    agent_id = payload["agent"]["id"]
    assert token.startswith("ipagent_")

    # Plaintext token must never be stored in DB
    with SessionLocal() as db:
        row = db.get(NetworkAgent, agent_id)
        assert row is not None
        assert row.token_hash != token
        assert token not in row.token_hash

    # Agent runtime rejects missing/invalid token
    assert client.post("/api/agent-runtime/heartbeat", json={}).status_code == 401
    assert (
        client.post(
            "/api/agent-runtime/heartbeat",
            headers={"X-Agent-Token": "wrong-token"},
            json={},
        ).status_code
        == 401
    )

    # Valid heartbeat brings agent online
    hb = client.post(
        "/api/agent-runtime/heartbeat",
        headers={"X-Agent-Token": token},
        json={
            "hostname": "COSMOS-WIN",
            "platform": "windows",
            "agent_version": "1.9.0",
            "interfaces": [
                {
                    "name": "Беспроводная сеть",
                    "ip": "192.168.3.223",
                    "prefix": 20,
                    "network": "192.168.0.0/20",
                    "status": "Up",
                    "physical": True,
                    "virtual": False,
                    "recommended": True,
                }
            ],
            "active_interface": {"name": "Беспроводная сеть", "ip": "192.168.3.223", "prefix": 20},
        },
    )
    assert hb.status_code == 200
    assert hb.json()["agent"]["status"] == "online"

    # Network policy denies out-of-scope CIDR
    denied = client.post(
        "/api/agents/jobs",
        json={"agent_id": agent_id, "target_cidr": "10.0.0.0/24"},
    )
    assert denied.status_code == 403

    # Seed an existing offline device to ensure agent results don't blindly mark non-responding offline
    with SessionLocal() as db:
        db.add(Device(ip_address="192.168.2.50", status="online", hostname="existing-tv"))
        db.commit()

    # Queue valid job
    job_resp = client.post(
        "/api/agents/jobs",
        json={
            "agent_id": agent_id,
            "job_type": "scan_segmented",
            "target_cidr": "192.168.2.0/24",
            "workers": 4,
        },
    )
    assert job_resp.status_code == 201
    job_uid = job_resp.json()["job"]["job_uid"]

    # Agent claims job
    claim = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token})
    assert claim.status_code == 200
    assert claim.json()["job"]["job_uid"] == job_uid
    assert claim.json()["job"]["status"] == "running"
    lease_token = claim.json()["job"]["lease_token"]
    assert lease_token

    # Stale or mismatched lease_token is rejected with 409 Conflict
    stale_prog = client.post(
        f"/api/agent-runtime/jobs/{job_uid}/progress",
        headers={"X-Agent-Token": token},
        json={
            "lease_token": "stale-lease-token",
            "progress_done": 10,
            "progress_total": 254,
        },
    )
    assert stale_prog.status_code == 409

    # Progress update + operator cancel request
    cancel = client.post(f"/api/agents/jobs/{job_uid}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["job"]["cancel_requested"] is True

    prog = client.post(
        f"/api/agent-runtime/jobs/{job_uid}/progress",
        headers={"X-Agent-Token": token},
        json={
            "lease_token": lease_token,
            "progress_done": 64,
            "progress_total": 254,
            "current_segment": "192.168.2.0/24",
            "completed_segments": [],
        },
    )
    assert prog.status_code == 200
    assert prog.json()["cancel_requested"] is True

    # Submit discovered host results
    res = client.post(
        f"/api/agent-runtime/jobs/{job_uid}/results",
        headers={"X-Agent-Token": token},
        json={
            "lease_token": lease_token,
            "status": "completed",
            "hosts": [
                {
                    "ip": "192.168.2.10",
                    "status": "online",
                    "mac": "0c:38:3e:11:22:33",
                    "hostname": "fanvil-201",
                    "vendor": "Fanvil Technology Co., Ltd.",
                    "latency_ms": 2.4,
                }
            ],
            "completed_segments": ["192.168.2.0/24"],
        },
    )
    assert res.status_code == 200
    assert res.json()["job"]["result_summary"]["online_devices"] == 1

    # Verify both devices in DB
    with SessionLocal() as db:
        new_dev = db.query(Device).filter(Device.ip_address == "192.168.2.10").one()
        assert new_dev.mac_address == "0c:38:3e:11:22:33"
        existing_dev = db.query(Device).filter(Device.ip_address == "192.168.2.50").one()
        assert existing_dev.status == "online"

    # Limited monitoring via ping_batch records HealthCheck and updates status
    mon_job = client.post(
        "/api/agents/jobs",
        json={
            "agent_id": agent_id,
            "job_type": "ping_batch",
            "target_cidr": "192.168.2.10/32",
            "workers": 1,
        },
    )
    assert mon_job.status_code == 201
    mon_uid = mon_job.json()["job"]["job_uid"]
    mon_claim = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token}).json()
    mon_lease = mon_claim["job"]["lease_token"]
    mon_res = client.post(
        f"/api/agent-runtime/jobs/{mon_uid}/results",
        headers={"X-Agent-Token": token},
        json={
            "lease_token": mon_lease,
            "status": "completed",
            "hosts": [{"ip": "192.168.2.10", "status": "online", "latency_ms": 1.8}],
            "completed_segments": ["192.168.2.10/32"],
        },
    )
    assert mon_res.status_code == 200
    hc = client.get(f"/api/devices/{new_dev.id}/health").json()
    assert len(hc["checks"]) == 1
    assert hc["checks"][0]["status"] == "online"
    assert hc["checks"][0]["latency_ms"] == 1.8

    # Duplicate result submission is idempotent and ignored once completed
    dup = client.post(
        f"/api/agent-runtime/jobs/{mon_uid}/results",
        headers={"X-Agent-Token": token},
        json={
            "status": "completed",
            "hosts": [{"ip": "192.168.2.10", "status": "offline", "latency_ms": None}],
            "completed_segments": ["192.168.2.10/32"],
        },
    )
    assert dup.status_code == 200
    assert len(client.get(f"/api/devices/{new_dev.id}/health").json()["checks"]) == 1

    # Priority: ping_batch is claimed ahead of queued scan_segmented, and duplicate ping_batch is deduplicated
    scan_q = client.post(
        "/api/agents/jobs",
        json={"agent_id": agent_id, "job_type": "scan_segmented", "target_cidr": "192.168.8.0/24"},
    )
    assert scan_q.status_code == 201
    p1 = client.post(
        "/api/agents/jobs",
        json={"agent_id": agent_id, "job_type": "ping_batch", "target_cidr": "192.168.1.1/32", "workers": 1},
    )
    p2 = client.post(
        "/api/agents/jobs",
        json={"agent_id": agent_id, "job_type": "ping_batch", "target_cidr": "192.168.1.1/32", "workers": 1},
    )
    assert p1.json()["job"]["job_uid"] == p2.json()["job"]["job_uid"]

    next_claim = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": token}).json()
    assert next_claim["job"]["job_type"] == "ping_batch"


def test_vpn_route_allowlist_fail_closed_and_opt_in(monkeypatch):
    import json
    from types import SimpleNamespace
    from agent.windows_agent import parse_allowed_vpn_interfaces
    from app.services import interfaces as if_svc

    assert parse_allowed_vpn_interfaces(
        ["cosmos-remote-admin, wg0", "cosmos-remote-admin"],
        "tun-ops, wg0",
    ) == ["cosmos-remote-admin", "wg0", "tun-ops"]

    monkeypatch.setattr(if_svc.platform, "system", lambda: "Windows")

    def fake_run_factory(alias: str, desc: str = "WireGuard Tunnel"):
        def _fake_run(*args, **kwargs):
            payload = {
                "found": True,
                "interface_index": 42,
                "interface_alias": alias,
                "description": desc,
                "physical": False,
                "source_ip": "10.99.0.2",
                "next_hop": "0.0.0.0",
                "destination_prefix": "192.168.0.0/20",
            }
            return SimpleNamespace(stdout=json.dumps(payload))

        return _fake_run

    # Fail-closed by default: both VPN adapters rejected
    monkeypatch.setattr(if_svc.subprocess, "run", fake_run_factory("cosmos-remote-admin"))
    blocked_default = if_svc.verify_route_for_cidr("192.168.1.1/32", interface_ip="192.168.3.223")
    assert blocked_default["ok"] is False
    assert "cosmos-remote-admin" in blocked_default["reason"]

    # Explicit allowlist permits only the named admin VPN adapter (case-insensitive)
    allowed = if_svc.verify_route_for_cidr(
        "192.168.1.1/32",
        interface_ip="192.168.3.223",
        allowed_vpn_interfaces=["COSMOS-REMOTE-ADMIN"],
    )
    assert allowed["ok"] is True
    assert allowed["interface_alias"] == "cosmos-remote-admin"

    # Unlisted VPN adapters remain blocked even when allowlist is non-empty
    monkeypatch.setattr(if_svc.subprocess, "run", fake_run_factory("happ-default-tun"))
    blocked_other = if_svc.verify_route_for_cidr(
        "192.168.1.1/32",
        interface_ip="192.168.3.223",
        allowed_vpn_interfaces=["cosmos-remote-admin"],
    )
    assert blocked_other["ok"] is False
    assert "happ-default-tun" in blocked_other["reason"]

