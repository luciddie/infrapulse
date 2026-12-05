"""Read-only, bounded RouterOS REST client."""
import asyncio
import json
import ssl
from contextlib import asynccontextmanager
from types import MappingProxyType

import httpx

from app.services.routeros.config import RouterOsConfig


RESOURCES = MappingProxyType({
    "system": ("system/resource", "version,uptime,cpu-load,total-memory,free-memory,board-name,architecture-name"),
    "identity": ("system/identity", "name"),
    "interfaces": ("interface", ".id,name,type,mac-address,running,disabled,comment"),
    "interface_counters": ("interface", ".id,name,rx-byte,tx-byte,rx-error,tx-error,rx-drop,tx-drop"),
    "ethernet": ("interface/ethernet", ".id,name,mac-address,running,disabled"),
    "bridges": ("interface/bridge", ".id,name,mac-address,running,disabled,vlan-filtering"),
    "bridge_ports": ("interface/bridge/port", ".id,bridge,interface,pvid,disabled,inactive"),
    "bridge_vlans": ("interface/bridge/vlan", ".id,bridge,vlan-ids,tagged,untagged,current-tagged,current-untagged"),
    "vlan_interfaces_inventory": ("interface", "name,type,disabled,dynamic"),
    "vlan_bridges_inventory": ("interface/bridge", "name,disabled,vlan-filtering"),
    "vlan_ports_inventory": ("interface/bridge/port", "bridge,interface,pvid,disabled,inactive,dynamic"),
    "vlan_membership_inventory": ("interface/bridge/vlan", "bridge,vlan-ids,tagged,untagged,current-tagged,current-untagged,dynamic,disabled"),
    "vlan_logical_inventory": ("interface/vlan", "name,interface,vlan-id,disabled"),
    "config_interfaces": ("interface", "name,type,disabled,dynamic"),
    "config_bridges": ("interface/bridge", "name,disabled,vlan-filtering"),
    "config_bridge_ports": ("interface/bridge/port", "bridge,interface,pvid,disabled,dynamic"),
    "config_bridge_vlans": ("interface/bridge/vlan", "bridge,vlan-ids,tagged,untagged,dynamic"),
    "config_vlans": ("interface/vlan", "name,interface,vlan-id,disabled"),
    "config_ipv4": ("ip/address", "address,interface,disabled,dynamic"),
    "neighbors": ("ip/neighbor", ".id,interface,address,address6,mac-address,identity,platform,version,interface-name,discovered-by"),
})


class RouterOsFailure(Exception):
    """Sanitized collection error."""


class RouterOsClient:
    def __init__(self, client: httpx.AsyncClient, config: RouterOsConfig):
        self._client = client
        self._config = config

    async def read(self, resource: str) -> list[dict]:
        if resource not in RESOURCES:
            raise RouterOsFailure("unsupported")
        path, fields = RESOURCES[resource]
        try:
            async with self._client.stream(
                "GET", "/rest/" + path,
                params={".proplist": fields},
                headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            ) as response:
                if response.status_code in (401, 403):
                    raise RouterOsFailure("authentication")
                if response.status_code == 404:
                    raise RouterOsFailure("unsupported")
                if response.status_code != 200:
                    raise RouterOsFailure("protocol")
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise RouterOsFailure("protocol")
                body = bytearray()
                async for chunk in response.aiter_raw(chunk_size=8192):
                    if len(body) + len(chunk) > self._config.max_response_bytes:
                        raise RouterOsFailure("limit")
                    body.extend(chunk)
                data = json.loads(body)
                if isinstance(data, dict) and resource in ("system", "identity"):
                    data = [data]
                if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
                    raise RouterOsFailure("protocol")
                if len(data) > self._config.max_rows:
                    raise RouterOsFailure("limit")
                # RouterOS encodes scalar values as strings. Restrict returned
                # properties even if a server ignores .proplist.
                allowed = set(fields.split(","))
                return [{key: value for key, value in row.items() if key in allowed}
                        for row in data]
        except RouterOsFailure:
            raise
        except httpx.TimeoutException:
            raise RouterOsFailure("timeout") from None
        except (ValueError, RecursionError):
            raise RouterOsFailure("protocol") from None
        except httpx.HTTPError:
            raise RouterOsFailure("transport") from None


@asynccontextmanager
async def open_client(config: RouterOsConfig, target: str):
    address = config.authorize_target(target)
    try:
        context = ssl.create_default_context(cafile=str(config.ca_file) if config.ca_file else None)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
    except (OSError, ValueError):
        raise RouterOsFailure("tls_config") from None
    try:
        async with asyncio.timeout(config.deadline_seconds):
            async with httpx.AsyncClient(
                base_url=f"https://{address}:{config.port}",
                auth=(config.username.get_secret_value(), config.password.get_secret_value()),
                verify=context, trust_env=False, follow_redirects=False,
                timeout=config.timeout_seconds,
                limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
            ) as client:
                yield RouterOsClient(client, config)
    except TimeoutError:
        raise RouterOsFailure("timeout") from None
