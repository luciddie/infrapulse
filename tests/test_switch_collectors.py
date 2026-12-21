"""Tests for Phase 3: ORIGO, SNMP, LLDP, FDB connectors and L2 switch correlation."""
import base64
from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import paramiko
import pytest

from app.config import settings
from app.database import SessionLocal
from app.integrations.network_collectors import (
    BRIDGE_FDB_OIDS,
    FdbSdkConnector,
    LldpSdkConnector,
    ORIGO_READONLY_COMMANDS,
    OrigoConnector,
    POE_OIDS,
    SnmpSdkConnector,
    is_safe_origo_readonly_command,
    parse_origo_lldp,
    parse_origo_mac_table,
    parse_origo_poe,
    parse_origo_vlans,
)
from app.integrations.sdk import get_connector
from app.main import app
from app.models.device import Device
from app.models.network_agent import IntegrationSnapshot, NetworkAgent
from app.repositories import network_agents as agent_repo
from app.services.lldp.oids import LOCAL_OIDS as LLDP_LOCAL_OIDS, REMOTE_OIDS as LLDP_REMOTE_OIDS
from app.services.snmp.oids import INTERFACE_OIDS
from app.services.switch_correlation import correlate_switch_observations


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _headers():
    return {"X-API-Key": settings.api_key.get_secret_value()} if settings.api_key else {}


def test_origo_parsers_and_readonly_allowlist():
    assert is_safe_origo_readonly_command(ORIGO_READONLY_COMMANDS["mac_table"]) is True
    assert is_safe_origo_readonly_command("configure terminal") is False
    assert is_safe_origo_readonly_command("show vlan; reload") is False

    macs = parse_origo_mac_table(
        " 10   00:11:22:33:44:55   dynamic   Gi1/0/5\n"
        " 20   aa11.bb22.cc33      dynamic   Gi1/0/24\n"
    )
    assert len(macs) == 2
    assert macs[0]["mac"] == "00:11:22:33:44:55"
    assert macs[0]["vlan_id"] == 10
    assert macs[0]["port"] == "Gi1/0/5"
    assert macs[1]["mac"] == "aa:11:bb:22:cc:33"

    lldp = parse_origo_lldp("Gi1/0/24  00:11:22:33:44:01  ether1  Cosmos-CCR2004\n")
    assert len(lldp) == 1
    assert lldp[0]["local_port"] == "Gi1/0/24"
    assert lldp[0]["remote_sys_name"] == "Cosmos-CCR2004"

    vlans = parse_origo_vlans("10 Management Gi1/0/1-24\n20 GuestWifi Gi1/0/24\n")
    assert len(vlans) == 2
    assert vlans[1]["vlan_id"] == 20 and vlans[1]["name"] == "GuestWifi"

    poe = parse_origo_poe("Gi1/0/5 delivering 7.4W\nGi1/0/6 disabled 0W\n")
    assert len(poe) == 2
    assert poe[0]["status"] == "delivering" and poe[0]["power_watts"] == 7.4


def test_snmp_lldp_fdb_origo_snmp_mock_collection(monkeypatch):
    class FakeSnmpWalkClient:
        def __init__(self, **_kwargs):
            pass

        def get_scalars(self, _oids):
            return {"sysName": "ORIGO-SW-01", "sysDescr": "OS3152P"}

        def walk_oid(self, base_oid: str):
            if base_oid == INTERFACE_OIDS["ifDescr"]:
                return [(f"{base_oid}.1", "Gi1/0/1"), (f"{base_oid}.2", "Gi1/0/24")]
            if base_oid == INTERFACE_OIDS["ifPhysAddress"]:
                return [(f"{base_oid}.1", "001122334401")]
            if base_oid == BRIDGE_FDB_OIDS["dot1dBasePortIfIndex"]:
                return [(f"{base_oid}.1", "1"), (f"{base_oid}.24", "24")]
            if base_oid == BRIDGE_FDB_OIDS["dot1dTpFdbAddress"]:
                return [(f"{base_oid}.0.17.34.51.68.85", "001122334455")]
            if base_oid == BRIDGE_FDB_OIDS["dot1dTpFdbPort"]:
                return [(f"{base_oid}.0.17.34.51.68.85", "1")]
            if base_oid == BRIDGE_FDB_OIDS["dot1qTpFdbPort"]:
                return [(f"{base_oid}.10.0.17.34.51.68.86", "24")]
            if base_oid == LLDP_LOCAL_OIDS["lldpLocPortId"]:
                return [(f"{base_oid}.24", "Gi1/0/24")]
            if base_oid == LLDP_REMOTE_OIDS["lldpRemSysName"]:
                return [(f"{base_oid}.0.24.1", "Cosmos-CCR2004")]
            if base_oid == LLDP_REMOTE_OIDS["lldpRemChassisId"]:
                return [(f"{base_oid}.0.24.1", "AA:BB:CC:DD:EE:01")]
            if base_oid == BRIDGE_FDB_OIDS["dot1qVlanStaticName"]:
                return [(f"{base_oid}.10", "Management")]
            if base_oid == POE_OIDS["pethPsePortDetectionStatus"]:
                return [(f"{base_oid}.1", "deliveringPower")]
            return []

    monkeypatch.setattr("app.integrations.network_collectors.SnmpWalkClient", FakeSnmpWalkClient)

    for vendor, cls in (
        ("snmp", SnmpSdkConnector),
        ("lldp", LldpSdkConnector),
        ("fdb", FdbSdkConnector),
        ("origo", OrigoConnector),
    ):
        conn = get_connector(vendor)
        assert isinstance(conn, cls)
        res = conn.collect_readonly(
            host="192.168.4.90",
            config={"transport": "snmp", "port": 161},
            credentials={"community": "public_ro"},
        )
        assert res.ok is True
        assert len(res.observations) >= 1

    origo_res = OrigoConnector().collect_readonly(
        host="192.168.4.90",
        config={"transport": "snmp"},
        credentials={"community": "public_ro"},
    )
    kinds = {o.kind for o in origo_res.observations}
    assert {"system_info", "interface", "fdb_entry", "lldp_neighbor", "vlan", "poe_port"} <= kinds


def test_origo_ssh_mock_collection(monkeypatch):
    key = paramiko.RSAKey.generate(2048)
    fp = "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode("ascii").rstrip("=")

    class FakeStdout:
        def __init__(self, text: str):
            self._text = text

        def read(self, _n: int = -1) -> bytes:
            return self._text.encode("utf-8")

    class FakeSSH:
        def set_missing_host_key_policy(self, _p):
            pass

        def connect(self, **_kw):
            pass

        def exec_command(self, cmd: str, timeout: int = 10):
            assert is_safe_origo_readonly_command(cmd)
            if "mac-address-table" in cmd:
                return None, FakeStdout(" 10  00:11:22:33:44:55  dynamic  Gi1/0/5\n"), FakeStdout("")
            if "lldp" in cmd:
                return None, FakeStdout("Gi1/0/24  00:11:22:33:44:01  ether1  CCR2004\n"), FakeStdout("")
            return None, FakeStdout(""), FakeStdout("")

        def close(self):
            pass

    monkeypatch.setattr("app.integrations.network_collectors.paramiko.SSHClient", FakeSSH)
    res = OrigoConnector().collect_readonly(
        host="192.168.4.90",
        config={"transport": "ssh", "port": 22, "ssh_host_key_sha256": fp},
        credentials={"username": "ro", "password": "pw"},
    )
    assert res.ok is True
    assert {o.kind for o in res.observations} >= {"fdb_entry", "lldp_neighbor"}


def test_correlate_switch_observations_uplink_vs_access_and_delegation(client):
    with SessionLocal() as db:
        dev = Device(
            ip_address="192.168.10.50",
            mac_address="00:11:22:33:44:55",
            hostname="Manual-Room-101-Phone",
            vendor="Fanvil",
            category="IP Phone",
            status="online",
        )
        agent = NetworkAgent(
            name="l2-agent",
            agent_uid=uuid4(),
            token_hash=agent_repo.hash_agent_token("tok-l2-1"),
            status="online",
            capabilities_json={"collector_collect": True},
            allowed_cidrs="192.168.0.0/20",
            last_heartbeat_at=datetime.now(timezone.utc),
        )
        db.add_all([dev, agent])
        db.commit()
        db.refresh(dev)
        db.refresh(agent)
        agent_id = agent.id

        summary = correlate_switch_observations(
            db,
            [
                {"kind": "fdb_entry", "data": {"mac": "00:11:22:33:44:55", "port": "Gi1/0/5", "vlan_id": 10}},
                {"kind": "fdb_entry", "data": {"mac": "aa:bb:cc:dd:ee:01", "port": "Gi1/0/24", "vlan_id": 10}},
                {"kind": "fdb_entry", "data": {"mac": "aa:bb:cc:dd:ee:02", "port": "Gi1/0/24", "vlan_id": 10}},
                {"kind": "lldp_neighbor", "data": {"local_port": "Gi1/0/24", "remote_sys_name": "CCR2004"}},
            ],
            source_vendor="origo",
            source_host="192.168.4.90",
        )
        db.commit()
        db.refresh(dev)
        assert dev.hostname == "Manual-Room-101-Phone"
        assert summary["correlation"]["matched_devices"] == 1
        assert summary["correlation"]["access_port_bindings"] == 1
        assert summary["uplink_ports"] == ["Gi1/0/24"]

    # End-to-end collector_collect delegation for ORIGO
    c_res = client.post(
        "/api/integration-sdk/connections",
        headers=_headers(),
        json={
            "name": "ORIGO Switch 90",
            "vendor": "origo",
            "host": "192.168.4.90",
            "port": 161,
            "protocol": "snmp",
            "config": {"transport": "snmp", "credential_ref": "origo_ro"},
        },
    )
    assert c_res.status_code == 201
    conn_id = c_res.json()["connection"]["id"]

    q_res = client.post(
        f"/api/integration-sdk/connections/{conn_id}/collect",
        headers=_headers(),
        json={"agent_id": agent_id},
    )
    assert q_res.status_code == 200
    job_uid = q_res.json()["job"]["job_uid"]

    claim = client.post("/api/agent-runtime/jobs/claim", headers={"X-Agent-Token": "tok-l2-1"})
    assert claim.status_code == 200
    claimed = claim.json()["job"]
    assert claimed["collector_spec"]["vendor"] == "origo"

    sub = client.post(
        f"/api/agent-runtime/jobs/{job_uid}/collector-results",
        headers={"X-Agent-Token": "tok-l2-1"},
        json={
            "lease_token": claimed["lease_token"],
            "status": "completed",
            "observations": [
                {
                    "kind": "fdb_entry",
                    "source_vendor": "origo",
                    "source_host": "192.168.4.90",
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "provenance": "origo:snmp:agent=1",
                    "data": {"mac": "00:11:22:33:44:55", "port": "Gi1/0/5", "vlan_id": 10},
                }
            ],
        },
    )
    assert sub.status_code == 200
    assert sub.json()["job"]["status"] == "completed"

    l2 = client.get("/api/integration-sdk/l2/latest", headers=_headers())
    assert l2.status_code == 200
    assert l2.json()["available"] is True
    assert l2.json()["snapshot"]["counts"]["fdb_entry"] == 1
