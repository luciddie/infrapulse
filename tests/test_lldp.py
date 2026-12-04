from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import asyncio
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from pyasn1.type.univ import Integer

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.topology import NeighborObservation
from app.repositories.devices import upsert_device
from app.repositories.topology import upsert_interface, upsert_neighbor
from app.services.lldp import collector, service
from app.services.lldp.normalizer import normalize_neighbors, LocalPort, Neighbor
from app.services.lldp.resolver import resolve_local_interface, resolve_remote_device
from app.services.lldp.oids import LOCAL_OIDS, REMOTE_OIDS
from app.services.snmp.config import SnmpConfig
from app.services.snmp.transport import SnmpTransport, SnmpFailure
from app.services.topology_graph import project_links


def tables():
    key = (0, 7, 1)
    local = {"lldpLocPortIdSubtype": {(7,): 5}, "lldpLocPortId": {(7,): b"ether1"}}
    remote = {"lldpRemChassisIdSubtype": {key: 4},
              "lldpRemChassisId": {key: bytes.fromhex("001122334455")},
              "lldpRemPortIdSubtype": {key: 5}, "lldpRemPortId": {key: b"port24"}}
    return local, remote, {key + (1, 4, 192, 0, 2, 20): 2}


def test_normalization_and_ambiguous_management():
    local, remote, management = tables()
    result = normalize_neighbors(local, remote, management)
    assert result.rejected == 0
    row = result.neighbors[0]
    assert row.local_port.number == 7
    assert row.remote_chassis_id == "mac:00:11:22:33:44:55"
    assert row.remote_port_id == "type5:hex:706f72743234"
    assert row.remote_management_address == "192.0.2.20"
    management[(0, 7, 1, 1, 4, 192, 0, 2, 21)] = 2
    assert normalize_neighbors(local, remote, management).neighbors[0].remote_management_address is None
    remote.pop("lldpRemPortId")
    assert normalize_neighbors(local, remote, management).rejected == 1


def test_composite_walk():
    oid = REMOTE_OIDS["lldpRemChassisIdSubtype"]
    prefix = tuple(map(int, oid.split(".")))
    async def walk(*args, **kwargs):
        yield None, 0, 0, [(prefix + (0, 7, 1), Integer(4))]
    fake = SimpleNamespace(ObjectType=lambda x:x, ObjectIdentity=lambda x:x,
                           ContextData=lambda:None, walk_cmd=walk)
    transport = SnmpTransport(fake, None, None, None, 4)
    assert asyncio.run(transport.walk_lldp(oid)) == {(0, 7, 1): 4}
    with pytest.raises(SnmpFailure, match="unsupported"):
        asyncio.run(transport.walk_lldp("1.3.6.1.4.1"))
    assert not transport._valid_index((0, 7), "remote")


@pytest.fixture
def inventory(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    monkeypatch.setattr(settings, "network_policy_enabled", False)
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        a = upsert_device(db, {"ip": "192.0.2.10"})
        b = upsert_device(db, {"ip": "192.0.2.20"})
        a.mac_address = "00:AA:BB:CC:DD:EE"
        b.mac_address = "00:11:22:33:44:55"
        a.last_seen = b.last_seen = now
        db.flush()
        def port(device, key, name):
            return upsert_interface(db, device_id=device.id, collector="snmp",
                interface_key=key, name=name, observed_at=now,
                admin_status="up", oper_status="up").id
        return a.id, b.id, port(a, "1", "ether1"), port(b, "24", "port24"), now


def test_resolvers(inventory):
    a, b, pa, pb, now = inventory
    row = normalize_neighbors(*tables()).neighbors[0]
    cutoff = now - timedelta(seconds=60)
    with SessionLocal.begin() as db:
        assert resolve_local_interface(db, a, row.local_port, fresh_after=cutoff).id == pa
        assert resolve_remote_device(db, a, row, fresh_after=cutoff) == b
        assert resolve_local_interface(db, a, LocalPort(1, 7, b"1", None), fresh_after=cutoff) is None
        wrong = Neighbor(row.local_port, row.remote_chassis_id, row.remote_port_id, None, "192.0.2.99")
        assert resolve_remote_device(db, a, wrong, fresh_after=cutoff) is None


def test_collection_and_persistence(inventory, monkeypatch):
    a, b, pa, pb, now = inventory
    local, remote, management = tables()
    columns = {oid: local.get(name, {}) for name, oid in LOCAL_OIDS.items()}
    columns.update({oid: remote.get(name, {}) for name, oid in REMOTE_OIDS.items()})
    from app.services.lldp.oids import REMOTE_MANAGEMENT_OID
    columns[REMOTE_MANAGEMENT_OID] = management
    @asynccontextmanager
    async def opened(config, target):
        async def walk(oid):
            return columns[oid]
        yield SimpleNamespace(walk_lldp=walk)
    monkeypatch.setattr(collector, "open_transport", opened)
    cfg = SnmpConfig(enabled=True, allowed_networks=["192.0.2.0/24"],
                     username="fixture-user", auth_key="fixture-auth-key", priv_key="fixture-priv-key")
    saved = service.discover_neighbors(a, cfg)
    assert saved.outcome == "success"
    assert saved.observations_submitted == 1
    assert service.discover_neighbors(a, cfg).observations_submitted == 1
    with SessionLocal() as db:
        assert db.scalar(select(func.count(NeighborObservation.id))) == 1
        assert db.scalars(select(NeighborObservation)).one().remote_device_id == b


def test_graph_reciprocal_across_pages(inventory):
    a, b, pa, pb, now = inventory
    with SessionLocal.begin() as db:
        for port, target, chassis, remote in (
            (pa, b, "mac:00:11:22:33:44:55", "type5:hex:706f72743234"),
            (pb, a, "mac:00:AA:BB:CC:DD:EE", "type5:hex:657468657231"),
        ):
            upsert_neighbor(db, local_interface_id=port, protocol="lldp",
                remote_chassis_id=chassis, remote_port_id=remote,
                remote_device_id=target, observed_at=now,
                expires_at=now + timedelta(minutes=5))
    response = TestClient(app).get("/api/topology/graph?limit=1")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["links"][0]["status"] == "corroborated"
    assert len(data["links"][0]["evidence_ids"]) == 2


def test_stale_reverse_does_not_corroborate():
    now = datetime.now(timezone.utc)
    a = SimpleNamespace(id=1, device_id=1, name="a", interface_key="1", mac_address=None)
    b = SimpleNamespace(id=2, device_id=2, name="b", interface_key="2", mac_address=None)
    forward = SimpleNamespace(id=1, protocol="lldp", remote_device_id=2,
        remote_chassis_id="mac:00:11:22:33:44:55", remote_port_id="type5:hex:62",
        expires_at=now + timedelta(seconds=60))
    reverse = SimpleNamespace(id=2, protocol="lldp", remote_device_id=1,
        remote_chassis_id="mac:00:AA:BB:CC:DD:EE", remote_port_id="type5:hex:61",
        expires_at=now - timedelta(seconds=1))
    assert {row["status"] for row in project_links([(forward,a),(reverse,b)], now)} == {"one_sided","stale"}
