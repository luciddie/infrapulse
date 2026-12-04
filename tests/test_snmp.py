import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy import select, func
from pyasn1.type.univ import Integer, OctetString

from app.config import settings
from app.database import SessionLocal
from app.models.device import Device
from app.models.topology import NetworkInterface, CollectionRun
from app.repositories.devices import upsert_device
from app.security import NetworkPolicyError
from app.services.snmp import collector, service
from app.services.snmp.config import SnmpConfig
from app.services.snmp.normalizer import normalize_interfaces
from app.services.snmp.oids import SYSTEM_OIDS, INTERFACE_OIDS
from app.services.snmp.transport import SnmpTransport, SnmpFailure


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", False)
    return SnmpConfig(enabled=True, allowed_networks=["192.0.2.0/24"],
                      username="fixture-user", auth_key="fixture-auth-key",
                      priv_key="fixture-priv-key")


def test_config_disabled_and_allowlist(config):
    with pytest.raises(NetworkPolicyError):
        SnmpConfig().authorize_target("192.0.2.10")
    with pytest.raises(ValidationError):
        SnmpConfig(enabled=True)
    assert str(config.authorize_target("192.0.2.10")) == "192.0.2.10"
    for target in ("198.51.100.10", "192.0.2.255", "localhost", "127.0.0.1"):
        with pytest.raises(NetworkPolicyError):
            config.authorize_target(target)
    assert "fixture-auth-key" not in repr(config)
    assert "fixture-priv-key" not in config.model_dump_json()


def test_global_policy(config, monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", True)
    monkeypatch.setattr(settings, "allowed_networks", "198.51.100.0/24")
    with pytest.raises(NetworkPolicyError):
        config.authorize_target("192.0.2.10")


def test_normalization():
    rows = normalize_interfaces({
        "ifName": {1: b"ether1\x00"},
        "ifDescr": {2: b"uplink"},
        "ifSpeed": {1: 4294967295},
        "ifHighSpeed": {1: 10000},
        "ifPhysAddress": {1: bytes.fromhex("001122334455"), 2: bytes(6)},
        "ifAdminStatus": {1: 1}, "ifOperStatus": {1: 7},
    })
    assert rows[0].name == "ether1"
    assert rows[0].speed_bps == 10_000_000_000
    assert rows[0].mac_address == "00:11:22:33:44:55"
    assert rows[0].oper_status == "lower_layer_down"
    assert rows[1].name == "uplink"
    assert rows[1].mac_address is None
    assert rows[1].oper_status == "unknown"
    with pytest.raises(ValueError):
        normalize_interfaces({"ifName": {1: "a", 2: "b"}}, max_interfaces=1)


def fake_transport(monkeypatch, *, missing_status=False, fail=False):
    @asynccontextmanager
    async def opened(config, target):
        async def get(oid):
            if fail:
                raise SnmpFailure("timeout")
            return b"fixture" if oid == SYSTEM_OIDS["sysName"] else None
        async def walk(oid):
            if oid == INTERFACE_OIDS["ifName"]:
                return {1: b"ether1"}
            if oid == INTERFACE_OIDS["ifAdminStatus"]:
                return {1: 1}
            if oid == INTERFACE_OIDS["ifOperStatus"] and not missing_status:
                return {1: 1}
            return {}
        yield SimpleNamespace(get=get, walk=walk)
    monkeypatch.setattr(collector, "open_transport", opened)


@pytest.mark.parametrize("missing_status,fail,expected", [
    (False, False, "success"), (True, False, "partial"), (False, True, "error"),
])
def test_collection_outcomes(config, monkeypatch, missing_status, fail, expected):
    fake_transport(monkeypatch, missing_status=missing_status, fail=fail)
    result = asyncio.run(collector.collect(config, "192.0.2.10"))
    assert result.outcome == expected
    assert len(result.interfaces) == (1 if expected == "success" else 0)
    if fail:
        assert result.error_code == "timeout"


def test_transport_get_and_oid_guard():
    oid = SYSTEM_OIDS["sysName"]
    fake = SimpleNamespace(ObjectType=lambda x: x, ObjectIdentity=lambda x: x,
                           ContextData=lambda: None,
                           get_cmd=AsyncMock(return_value=(None, 0, 0, [
                               (tuple(map(int, oid.split("."))), OctetString(b"router"))
                           ])))
    transport = SnmpTransport(fake, None, None, None, 1)
    assert asyncio.run(transport.get(oid)) == b"router"
    with pytest.raises(SnmpFailure, match="unsupported"):
        asyncio.run(transport.get("1.3.6.1.4.1"))
    assert fake.get_cmd.await_count == 1


def test_transport_walk_limit():
    oid = INTERFACE_OIDS["ifOperStatus"]
    prefix = tuple(map(int, oid.split(".")))
    async def walk(*args, **kwargs):
        for index in (1, 2):
            yield None, 0, 0, [(prefix + (index,), Integer(1))]
    fake = SimpleNamespace(ObjectType=lambda x: x, ObjectIdentity=lambda x: x,
                           ContextData=lambda: None, walk_cmd=walk)
    with pytest.raises(SnmpFailure, match="limit"):
        asyncio.run(SnmpTransport(fake, None, None, None, 1).walk(oid))


@pytest.fixture
def device_id():
    with SessionLocal.begin() as db:
        return upsert_device(db, {"ip": "192.0.2.10"}).id


def test_persistence_and_partial_preservation(config, monkeypatch, device_id):
    fake_transport(monkeypatch)
    saved = service.discover_device(device_id, config)
    assert saved.interfaces_submitted == 1
    fake_transport(monkeypatch, missing_status=True)
    assert service.discover_device(device_id, config).interfaces_submitted == 0
    with SessionLocal() as db:
        assert db.scalars(select(NetworkInterface)).one().oper_status == "up"
        assert db.scalar(select(func.count(CollectionRun.id))) == 2


def test_target_change_rejects_writes(config, monkeypatch, device_id):
    async def changed(cfg, target):
        with SessionLocal.begin() as db:
            db.get(Device, device_id).ip_address = "192.0.2.11"
        now = datetime.now(timezone.utc)
        return collector.DiscoveryResult(now, now, "error", "timeout",
                                         collector.SystemObservation(None, None, None, None), ())
    monkeypatch.setattr(service, "collect", changed)
    with pytest.raises(ValueError, match="target changed"):
        service.discover_device(device_id, config)
    with SessionLocal() as db:
        assert db.scalar(select(func.count(CollectionRun.id))) == 0
        assert db.scalar(select(func.count(NetworkInterface.id))) == 0


def test_policy_denial_no_io(config, monkeypatch, device_id):
    with SessionLocal.begin() as db:
        db.get(Device, device_id).ip_address = "198.51.100.10"
    mocked = AsyncMock()
    monkeypatch.setattr(service, "collect", mocked)
    with pytest.raises(NetworkPolicyError):
        service.discover_device(device_id, config)
    mocked.assert_not_called()


def test_library_api_compatibility():
    from pysnmp.hlapi.v3arch import asyncio as snmp
    assert callable(snmp.get_cmd)
    assert callable(snmp.walk_cmd)
    assert callable(snmp.UdpTransportTarget.create)
    assert callable(snmp.SnmpEngine.close_dispatcher)
    assert snmp.USM_AUTH_HMAC192_SHA256
    assert snmp.USM_PRIV_CFB128_AES
