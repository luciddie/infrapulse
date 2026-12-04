import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
import httpx
import pytest
from sqlalchemy import select, func
from app.config import settings
from app.database import SessionLocal
from app.models.topology import NetworkInterface, NeighborObservation, CollectionRun
from app.repositories.devices import upsert_device
from app.security import NetworkPolicyError
from app.services.routeros.config import RouterOsConfig
from app.services.routeros.client import RouterOsClient, RouterOsFailure
from app.services.routeros.resources import normalize_resources, parse_uptime
from app.services.routeros.interfaces import normalize_interfaces, vlan_ids
from app.services.routeros.neighbors import normalize_neighbors
from app.services.routeros import service


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", False)
    return RouterOsConfig(enabled=True, allowed_networks=["192.0.2.0/24"],
                          username="fixture", password="fixture-secret")


def test_policy(config):
    assert str(config.authorize_target("192.0.2.10")) == "192.0.2.10"
    for target in ("localhost", "127.0.0.1", "198.51.100.1", "192.0.2.255"):
        with pytest.raises(NetworkPolicyError):
            config.authorize_target(target)
    with pytest.raises(NetworkPolicyError):
        RouterOsConfig().authorize_target("192.0.2.10")
    assert "fixture-secret" not in repr(config)


class Body(httpx.AsyncByteStream):
    def __init__(self, value):
        self.value = value

    async def __aiter__(self):
        yield self.value


@pytest.mark.parametrize("status,body,error", [
    (200, b'[{"name":"ether1","secret":"ignored"}]', None),
    (302, b"", "protocol"), (401, b"", "authentication"),
    (404, b"", "unsupported"), (200, b"invalid", "protocol"),
])
def test_read_only_client(config, status, body, error):
    requests = []
    def handler(request):
        requests.append(request)
        assert request.method == "GET"
        assert request.url.path == "/rest/interface"
        assert ".proplist" in request.url.params
        return httpx.Response(status, stream=Body(body))
    async def run():
        async with httpx.AsyncClient(base_url="https://192.0.2.10",
                                     transport=httpx.MockTransport(handler),
                                     follow_redirects=False) as http:
            client = RouterOsClient(http, config)
            if error:
                with pytest.raises(RouterOsFailure, match=error):
                    await client.read("interfaces")
            else:
                assert await client.read("interfaces") == [{"name":"ether1"}]
            with pytest.raises(RouterOsFailure, match="unsupported"):
                await client.read("../system/reboot")
    asyncio.run(run())
    assert len(requests) == 1


def test_response_limit(config):
    async def run():
        cfg = config.model_copy(update={"max_response_bytes": 1024})
        transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=Body(b"x"*1025)))
        async with httpx.AsyncClient(base_url="https://192.0.2.10", transport=transport) as http:
            with pytest.raises(RouterOsFailure, match="limit"):
                await RouterOsClient(http, cfg).read("interfaces")
    asyncio.run(run())


def test_resources():
    result = normalize_resources({"version":"7.24", "uptime":"1w2d3h4m5s",
        "cpu-load":"12", "total-memory":"1000", "free-memory":"750"}, {"name":"lab"})
    assert result.memory_used_percent == 25
    assert result.uptime_seconds == 788645
    assert parse_uptime("1d02:03:04") == 93784
    assert parse_uptime("invalid") is None
    invalid = normalize_resources({"cpu-load":"101","total-memory":"10","free-memory":"20"}, {})
    assert invalid.cpu_load_percent is None and invalid.used_memory_bytes is None


def fixture_rows():
    return {
        "system":[{"version":"7.24","cpu-load":"12"}],
        "identity":[{"name":"lab"}],
        "interfaces":[{".id":"*1","name":"ether1","running":"true","disabled":"false"},
                      {".id":"*2","name":"bridge","running":"true","disabled":"false"}],
        "ethernet":[{"name":"ether1"}],
        "bridges":[{"name":"bridge","vlan-filtering":"true"}],
        "bridge_ports":[{"bridge":"bridge","interface":"ether1","pvid":"10"}],
        "bridge_vlans":[{"bridge":"bridge","vlan-ids":"10,20-21","tagged":"bridge","untagged":"ether1"}],
        "neighbors":[{"interface":"ether1","mac-address":"00:11:22:33:44:55",
                      "address":"192.0.2.20","identity":"switch","discovered-by":"lldp,mndp"}],
    }


def test_interface_snapshot():
    rows = fixture_rows()
    result = normalize_interfaces(*(rows[k] for k in ("interfaces","ethernet","bridges","bridge_ports","bridge_vlans")))
    assert result.interfaces[0].oper_status == "up"
    assert result.bridge_ports[0].pvid == 10
    assert result.bridge_vlans[0].vlan_ids == (10,20,21)
    assert result.bridge_vlans[0].current_tagged is None
    with pytest.raises(RouterOsFailure):
        vlan_ids("4095")


def test_neighbors():
    rows = fixture_rows()["neighbors"]
    result = normalize_neighbors(rows + rows + [{"interface":"unknown"}], ["ether1"])
    assert result.rejected == 1
    assert len(result.neighbors) == 1
    assert result.neighbors[0].protocols == ("lldp","mndp")


def test_persistence_and_partial(config, monkeypatch):
    with SessionLocal.begin() as db:
        device = upsert_device(db, {"ip":"192.0.2.10"})
        device_id = device.id
    rows = fixture_rows()
    @asynccontextmanager
    async def opened(cfg, target):
        async def read(resource):
            return rows[resource]
        yield SimpleNamespace(read=read)
    monkeypatch.setattr(service, "open_client", opened)
    saved = service.discover_router(device_id, config)
    assert saved.snapshot.outcome == "success"
    assert saved.interfaces_submitted == 2
    assert saved.neighbors_submitted == 1
    rows["interfaces"][0]["running"] = "false"
    rows["neighbors"].append({"interface":"unknown"})
    partial = service.discover_router(device_id, config)
    assert partial.snapshot.outcome == "partial"
    assert partial.interfaces_submitted == 0
    with SessionLocal() as db:
        port = db.scalar(select(NetworkInterface).where(NetworkInterface.name=="ether1"))
        assert port.oper_status == "up"
        assert db.scalar(select(func.count(NeighborObservation.id))) == 1
        assert db.scalar(select(func.count(CollectionRun.id))) == 2
