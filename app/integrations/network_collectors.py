"""Read-only ORIGO OS3152, SNMP, LLDP, and FDB connectors for Integration SDK."""
import asyncio
from datetime import datetime, timezone
import re
from types import MappingProxyType
from typing import Any

import paramiko

from app.integrations.mikrotik import _PinnedHostKeyPolicy, redact_secrets
from app.integrations.sdk import (
    CollectionResult,
    IntegrationConnector,
    IntegrationError,
    NormalizedObservation,
)
from app.services.lldp.oids import LOCAL_OIDS as LLDP_LOCAL_OIDS, REMOTE_OIDS as LLDP_REMOTE_OIDS
from app.services.snmp.oids import INTERFACE_OIDS, SYSTEM_OIDS

BRIDGE_FDB_OIDS = MappingProxyType({
    "dot1dBasePortIfIndex": "1.3.6.1.2.1.17.1.4.1.2",
    "dot1dTpFdbAddress": "1.3.6.1.2.1.17.4.3.1.1",
    "dot1dTpFdbPort": "1.3.6.1.2.1.17.4.3.1.2",
    "dot1dTpFdbStatus": "1.3.6.1.2.1.17.4.3.1.3",
    "dot1qTpFdbPort": "1.3.6.1.2.1.17.7.1.2.2.1.2",
    "dot1qVlanStaticName": "1.3.6.1.2.1.17.7.1.4.3.1.1",
})

POE_OIDS = MappingProxyType({
    "pethPsePortAdminEnable": "1.3.6.1.2.1.105.1.1.1.3",
    "pethPsePortDetectionStatus": "1.3.6.1.2.1.105.1.1.1.6",
    "pethMainPsePower": "1.3.6.1.2.1.105.1.3.1.1.2",
    "pethMainPseConsumptionPower": "1.3.6.1.2.1.105.1.3.1.1.4",
})

ORIGO_READONLY_COMMANDS: dict[str, str] = {
    "system_info": "show system",
    "interfaces": "show interfaces status",
    "mac_table": "show mac-address-table",
    "lldp_neighbors": "show lldp neighbors",
    "vlans": "show vlan",
    "poe_status": "show power inline",
}
_ALLOWED_ORIGO_SSH_COMMANDS = set(ORIGO_READONLY_COMMANDS.values())
_MAX_SNMP_ROWS = 2000
_MAC_PATTERN = re.compile(r"([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}|[0-9a-fA-F]{4}\.[0-9a-fA-F]{4}\.[0-9a-fA-F]{4})")


def is_safe_origo_readonly_command(command: str) -> bool:
    if command not in _ALLOWED_ORIGO_SSH_COMMANDS:
        return False
    return not any(ch in command for ch in (";", "|", "&", "$", "`", ">", "<", "\n", "\r"))


def _norm_mac(raw: Any) -> str | None:
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) == 6:
            return ":".join(f"{b:02x}" for b in raw)
        raw = raw.hex()
    text = str(raw or "").strip()
    cleaned = re.sub(r"[^0-9a-fA-F]", "", text).lower()
    if len(cleaned) != 12:
        return None
    return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))


def parse_origo_mac_table(raw: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        m = _MAC_PATTERN.search(line)
        if not m:
            continue
        mac = _norm_mac(m.group(1))
        if not mac:
            continue
        tokens = line.split()
        vlan_id = None
        port = None
        for tok in tokens:
            if tok.isdigit() and vlan_id is None and 1 <= int(tok) <= 4094:
                vlan_id = int(tok)
            elif re.match(r"^(?:gi|fa|te|eth|port|ge|xe)?\d+(?:/\d+)*$", tok, re.IGNORECASE):
                port = tok
        rows.append({"mac": mac, "vlan_id": vlan_id, "port": port or "unknown", "raw": line.strip()})
    return rows


def parse_origo_lldp(raw: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.lower().startswith(("local", "port", "---", "===")):
            continue
        parts = stripped.split()
        if len(parts) < 3:
            continue
        rows.append({
            "local_port": parts[0],
            "chassis_id": parts[1],
            "remote_port": parts[2],
            "remote_sys_name": " ".join(parts[3:]) if len(parts) > 3 else "",
        })
    return rows


def parse_origo_vlans(raw: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        stripped = line.strip()
        m = re.match(r"^(\d{1,4})\s+([A-Za-z0-9_.-]+)(?:\s+(.*))?$", stripped)
        if not m:
            continue
        vid = int(m.group(1))
        if 1 <= vid <= 4094:
            rows.append({"vlan_id": vid, "name": m.group(2), "ports": (m.group(3) or "").strip()})
    return rows


def parse_origo_poe(raw: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
        stripped = line.strip()
        m = re.match(r"^([A-Za-z0-9/_.-]+\d+)\s+(enabled|disabled|delivering|fault|searching)\b(.*)$", stripped, re.IGNORECASE)
        if not m:
            continue
        rest = m.group(3).strip()
        watts_m = re.search(r"(\d+(?:\.\d+)?)\s*w", rest, re.IGNORECASE)
        rows.append({
            "port": m.group(1),
            "status": m.group(2).lower(),
            "power_watts": float(watts_m.group(1)) if watts_m else None,
        })
    return rows


class SnmpWalkClient:
    """Bounded read-only SNMPv2c / SNMPv3 client using pysnmp."""

    def __init__(
        self,
        *,
        host: str,
        port: int = 161,
        credentials: dict[str, Any],
        timeout_seconds: float = 4.0,
        max_rows: int = _MAX_SNMP_ROWS,
    ) -> None:
        self.host = host
        self.port = port
        self.credentials = credentials
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 15.0))
        self.max_rows = max(1, min(int(max_rows), _MAX_SNMP_ROWS))

    def _build_auth(self, snmp_mod: Any) -> Any:
        version = str(self.credentials.get("snmp_version") or self.credentials.get("version") or "v2c").lower()
        if version in {"3", "v3"}:
            username = str(self.credentials.get("username") or "").strip()
            auth_key = str(self.credentials.get("auth_key") or "").strip()
            priv_key = str(self.credentials.get("priv_key") or "").strip()
            if not username:
                raise IntegrationError(code="missing_credentials", message="SNMPv3 username required", retryable=False)
            kwargs: dict[str, Any] = {}
            if auth_key:
                kwargs["authKey"] = auth_key
                kwargs["authProtocol"] = snmp_mod.USM_AUTH_HMAC192_SHA256
            if priv_key:
                kwargs["privKey"] = priv_key
                kwargs["privProtocol"] = snmp_mod.USM_PRIV_CFB128_AES
            return snmp_mod.UsmUserData(username, **kwargs)
        community = str(self.credentials.get("community") or "").strip()
        if not community:
            raise IntegrationError(code="missing_credentials", message="SNMP community string required", retryable=False)
        return snmp_mod.CommunityData(community, mpModel=1)

    async def _async_get_many(self, oids: dict[str, str]) -> dict[str, Any]:
        from pysnmp.hlapi.v3arch import asyncio as snmp

        engine = snmp.SnmpEngine()
        results: dict[str, Any] = {}
        try:
            auth = self._build_auth(snmp)
            peer = await snmp.UdpTransportTarget.create(
                (self.host, self.port), timeout=self.timeout_seconds, retries=0
            )
            for name, oid in oids.items():
                err_ind, err_status, _idx, var_binds = await snmp.get_cmd(
                    engine, auth, peer, snmp.ContextData(), snmp.ObjectType(snmp.ObjectIdentity(oid))
                )
                if err_ind or err_status:
                    continue
                for _, val in var_binds:
                    results[name] = val.prettyPrint()
            return results
        finally:
            engine.close_dispatcher()

    async def _async_walk(self, base_oid: str) -> list[tuple[str, Any]]:
        from pysnmp.hlapi.v3arch import asyncio as snmp

        engine = snmp.SnmpEngine()
        rows: list[tuple[str, Any]] = []
        try:
            auth = self._build_auth(snmp)
            peer = await snmp.UdpTransportTarget.create(
                (self.host, self.port), timeout=self.timeout_seconds, retries=0
            )
            async for err_ind, err_status, _idx, var_binds in snmp.walk_cmd(
                engine,
                auth,
                peer,
                snmp.ContextData(),
                snmp.ObjectType(snmp.ObjectIdentity(base_oid)),
                lexicographicMode=False,
            ):
                if err_ind or err_status:
                    break
                for oid, val in var_binds:
                    rows.append((str(oid), val.prettyPrint()))
                    if len(rows) >= self.max_rows:
                        return rows
            return rows
        finally:
            engine.close_dispatcher()

    def get_scalars(self, oids: dict[str, str]) -> dict[str, Any]:
        return asyncio.run(self._async_get_many(oids))

    def walk_oid(self, base_oid: str) -> list[tuple[str, Any]]:
        return asyncio.run(self._async_walk(base_oid))


def _collect_snmp_tables(
    client: SnmpWalkClient,
    *,
    host: str,
    vendor: str,
    provenance: str,
    include_system: bool = True,
    include_interfaces: bool = True,
    include_fdb: bool = True,
    include_lldp: bool = True,
    include_vlans: bool = False,
    include_poe: bool = False,
) -> list[NormalizedObservation]:
    now = datetime.now(timezone.utc).isoformat()
    observations: list[NormalizedObservation] = []

    if include_system:
        sys_data = client.get_scalars(dict(SYSTEM_OIDS))
        if sys_data:
            observations.append(
                NormalizedObservation(
                    kind="system_info",
                    source_vendor=vendor,
                    source_host=host,
                    observed_at=now,
                    provenance=provenance,
                    data=sys_data,
                )
            )

    if include_interfaces:
        if_map: dict[str, dict[str, Any]] = {}
        for col in ("ifDescr", "ifPhysAddress", "ifAdminStatus", "ifOperStatus", "ifHighSpeed", "ifAlias"):
            base = INTERFACE_OIDS[col]
            for oid, val in client.walk_oid(base):
                idx = oid.split(".")[-1]
                entry = if_map.setdefault(idx, {"if_index": int(idx) if idx.isdigit() else idx})
                entry[col] = _norm_mac(val) or val if col == "ifPhysAddress" else val
        for entry in if_map.values():
            observations.append(
                NormalizedObservation(
                    kind="interface",
                    source_vendor=vendor,
                    source_host=host,
                    observed_at=now,
                    provenance=provenance,
                    data=entry,
                )
            )

    if include_fdb:
        port_to_if: dict[str, int] = {}
        for oid, val in client.walk_oid(BRIDGE_FDB_OIDS["dot1dBasePortIfIndex"]):
            bport = oid.split(".")[-1]
            try:
                port_to_if[bport] = int(val)
            except (TypeError, ValueError):
                pass

        fdb_macs: dict[str, str] = {}
        for oid, val in client.walk_oid(BRIDGE_FDB_OIDS["dot1dTpFdbAddress"]):
            suffix = oid[len(BRIDGE_FDB_OIDS["dot1dTpFdbAddress"]) + 1 :]
            mac = _norm_mac(val)
            if mac:
                fdb_macs[suffix] = mac

        fdb_ports: dict[str, str] = {}
        for oid, val in client.walk_oid(BRIDGE_FDB_OIDS["dot1dTpFdbPort"]):
            suffix = oid[len(BRIDGE_FDB_OIDS["dot1dTpFdbPort"]) + 1 :]
            fdb_ports[suffix] = str(val)

        for suffix, mac in fdb_macs.items():
            bport = fdb_ports.get(suffix, "")
            observations.append(
                NormalizedObservation(
                    kind="fdb_entry",
                    source_vendor=vendor,
                    source_host=host,
                    observed_at=now,
                    provenance=provenance,
                    data={
                        "mac": mac,
                        "bridge_port": bport,
                        "if_index": port_to_if.get(bport),
                    },
                )
            )

        for oid, val in client.walk_oid(BRIDGE_FDB_OIDS["dot1qTpFdbPort"]):
            parts = oid[len(BRIDGE_FDB_OIDS["dot1qTpFdbPort"]) + 1 :].split(".")
            if len(parts) >= 7:
                vlan_id = int(parts[0]) if parts[0].isdigit() else None
                mac = ":".join(f"{int(p):02x}" for p in parts[1:7] if p.isdigit())
                if len(mac) == 17:
                    observations.append(
                        NormalizedObservation(
                            kind="fdb_entry",
                            source_vendor=vendor,
                            source_host=host,
                            observed_at=now,
                            provenance=provenance,
                            data={
                                "mac": mac,
                                "vlan_id": vlan_id,
                                "bridge_port": str(val),
                                "if_index": port_to_if.get(str(val)),
                            },
                        )
                    )

    if include_lldp:
        loc_ports: dict[str, str] = {}
        for oid, val in client.walk_oid(LLDP_LOCAL_OIDS["lldpLocPortId"]):
            loc_ports[oid.split(".")[-1]] = str(val)

        rem_rows: dict[str, dict[str, Any]] = {}
        for key, field_name in (
            ("lldpRemChassisId", "chassis_id"),
            ("lldpRemPortId", "remote_port"),
            ("lldpRemPortDesc", "remote_port_desc"),
            ("lldpRemSysName", "remote_sys_name"),
        ):
            base = LLDP_REMOTE_OIDS[key]
            for oid, val in client.walk_oid(base):
                suffix = oid[len(base) + 1 :]
                parts = suffix.split(".")
                loc_num = parts[1] if len(parts) >= 2 else ""
                row = rem_rows.setdefault(
                    suffix,
                    {"local_port_num": loc_num, "local_port": loc_ports.get(loc_num, loc_num)},
                )
                row[field_name] = str(val)
        for row in rem_rows.values():
            observations.append(
                NormalizedObservation(
                    kind="lldp_neighbor",
                    source_vendor=vendor,
                    source_host=host,
                    observed_at=now,
                    provenance=provenance,
                    data=row,
                )
            )

    if include_vlans:
        for oid, val in client.walk_oid(BRIDGE_FDB_OIDS["dot1qVlanStaticName"]):
            vid_str = oid.split(".")[-1]
            if vid_str.isdigit():
                observations.append(
                    NormalizedObservation(
                        kind="vlan",
                        source_vendor=vendor,
                        source_host=host,
                        observed_at=now,
                        provenance=provenance,
                        data={"vlan_id": int(vid_str), "name": str(val)},
                    )
                )

    if include_poe:
        for oid, val in client.walk_oid(POE_OIDS["pethPsePortDetectionStatus"]):
            port_id = oid.split(".")[-1]
            observations.append(
                NormalizedObservation(
                    kind="poe_port",
                    source_vendor=vendor,
                    source_host=host,
                    observed_at=now,
                    provenance=provenance,
                    data={"port": port_id, "detection_status": str(val)},
                )
            )

    return observations


class _BaseSnmpConnector(IntegrationConnector):
    vendor = "snmp"
    capabilities = ["sys_info", "if_mib", "bridge_mib", "lldp_mib"]

    def validate_connection(self, config: dict[str, Any], credentials: dict[str, Any]) -> tuple[bool, IntegrationError | None]:
        host = str(config.get("host") or "").strip()
        if not host:
            return False, IntegrationError(code="invalid_config", message="Host is required", retryable=False)
        version = str(credentials.get("snmp_version") or credentials.get("version") or config.get("snmp_version") or "v2c").lower()
        if version in {"3", "v3"}:
            if not credentials.get("username") and not config.get("credential_ref"):
                return False, IntegrationError(code="missing_credentials", message="SNMPv3 username required", retryable=False)
        elif not credentials.get("community") and not config.get("credential_ref"):
            return False, IntegrationError(code="missing_credentials", message="SNMP community string required", retryable=False)
        return True, None

    def discover_capabilities(self, config: dict[str, Any], credentials: dict[str, Any]) -> list[str]:
        return list(self.capabilities)


class SnmpSdkConnector(_BaseSnmpConnector):
    vendor = "snmp"
    capabilities = ["sys_info", "if_mib", "bridge_mib", "lldp_mib", "vlans"]

    def collect_readonly(
        self,
        *,
        host: str,
        config: dict[str, Any],
        credentials: dict[str, Any],
        agent_id: int | None = None,
    ) -> CollectionResult:
        ok, err = self.validate_connection({"host": host, **config}, credentials)
        if not ok:
            return CollectionResult(ok=False, error=err)
        port = int(config.get("port") or 161)
        provenance = f"snmp:agent={agent_id}" if agent_id is not None else "snmp:direct"
        client = SnmpWalkClient(host=host, port=port, credentials=credentials, timeout_seconds=float(config.get("timeout_seconds") or 4.0))
        try:
            obs = _collect_snmp_tables(
                client,
                host=host,
                vendor=self.vendor,
                provenance=provenance,
                include_system=True,
                include_interfaces=True,
                include_fdb=True,
                include_lldp=True,
                include_vlans=True,
            )
            return CollectionResult(ok=True, observations=obs)
        except IntegrationError as exc:
            return CollectionResult(ok=False, error=exc)
        except Exception as exc:
            return CollectionResult(
                ok=False,
                error=IntegrationError(
                    code="snmp_collection_failed",
                    message=redact_secrets(str(exc), credentials),
                    retryable=True,
                ),
            )


class LldpSdkConnector(_BaseSnmpConnector):
    vendor = "lldp"
    capabilities = ["lldp_neighbors", "chassis_id", "port_id"]

    def collect_readonly(
        self,
        *,
        host: str,
        config: dict[str, Any],
        credentials: dict[str, Any],
        agent_id: int | None = None,
    ) -> CollectionResult:
        ok, err = self.validate_connection({"host": host, **config}, credentials)
        if not ok:
            return CollectionResult(ok=False, error=err)
        port = int(config.get("port") or 161)
        provenance = f"lldp:agent={agent_id}" if agent_id is not None else "lldp:direct"
        client = SnmpWalkClient(host=host, port=port, credentials=credentials, timeout_seconds=float(config.get("timeout_seconds") or 4.0))
        try:
            obs = _collect_snmp_tables(
                client,
                host=host,
                vendor=self.vendor,
                provenance=provenance,
                include_system=False,
                include_interfaces=False,
                include_fdb=False,
                include_lldp=True,
            )
            return CollectionResult(ok=True, observations=obs)
        except IntegrationError as exc:
            return CollectionResult(ok=False, error=exc)
        except Exception as exc:
            return CollectionResult(
                ok=False,
                error=IntegrationError(
                    code="lldp_collection_failed",
                    message=redact_secrets(str(exc), credentials),
                    retryable=True,
                ),
            )


class FdbSdkConnector(_BaseSnmpConnector):
    vendor = "fdb"
    capabilities = ["mac_table", "vlan_mac_mapping", "port_ifindex_mapping"]

    def collect_readonly(
        self,
        *,
        host: str,
        config: dict[str, Any],
        credentials: dict[str, Any],
        agent_id: int | None = None,
    ) -> CollectionResult:
        ok, err = self.validate_connection({"host": host, **config}, credentials)
        if not ok:
            return CollectionResult(ok=False, error=err)
        port = int(config.get("port") or 161)
        provenance = f"fdb:agent={agent_id}" if agent_id is not None else "fdb:direct"
        client = SnmpWalkClient(host=host, port=port, credentials=credentials, timeout_seconds=float(config.get("timeout_seconds") or 4.0))
        try:
            obs = _collect_snmp_tables(
                client,
                host=host,
                vendor=self.vendor,
                provenance=provenance,
                include_system=False,
                include_interfaces=False,
                include_fdb=True,
                include_lldp=False,
            )
            return CollectionResult(ok=True, observations=obs)
        except IntegrationError as exc:
            return CollectionResult(ok=False, error=exc)
        except Exception as exc:
            return CollectionResult(
                ok=False,
                error=IntegrationError(
                    code="fdb_collection_failed",
                    message=redact_secrets(str(exc), credentials),
                    retryable=True,
                ),
            )


class OrigoConnector(IntegrationConnector):
    """Read-only connector for ORIGO OS3152 managed switches (SNMP or pinned SSH)."""

    vendor = "origo"

    def validate_connection(self, config: dict[str, Any], credentials: dict[str, Any]) -> tuple[bool, IntegrationError | None]:
        host = str(config.get("host") or "").strip()
        if not host:
            return False, IntegrationError(code="invalid_config", message="Host is required", retryable=False)
        transport = str(config.get("transport") or "snmp").lower()
        if transport not in {"snmp", "ssh"}:
            return False, IntegrationError(code="invalid_transport", message="Transport must be 'snmp' or 'ssh'", retryable=False)
        if transport == "ssh":
            if not config.get("ssh_host_key_sha256"):
                return False, IntegrationError(
                    code="missing_host_key",
                    message="Pinned ssh_host_key_sha256 is required for ORIGO SSH",
                    retryable=False,
                )
            if not config.get("credential_ref") and not credentials.get("username"):
                return False, IntegrationError(code="missing_credentials", message="SSH username required", retryable=False)
        else:
            if not config.get("credential_ref") and not credentials.get("community") and not credentials.get("username"):
                return False, IntegrationError(code="missing_credentials", message="SNMP community or SNMPv3 username required", retryable=False)
        return True, None

    def discover_capabilities(self, config: dict[str, Any], credentials: dict[str, Any]) -> list[str]:
        return ["fdb", "lldp_neighbors", "port_mapping", "vlans", "poe_status"]

    def _collect_ssh(
        self,
        *,
        host: str,
        port: int,
        config: dict[str, Any],
        credentials: dict[str, Any],
        agent_id: int | None,
    ) -> list[NormalizedObservation]:
        expected_fp = str(config.get("ssh_host_key_sha256") or "")
        timeout = max(2.0, min(float(config.get("timeout_seconds") or 10.0), 30.0))
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(_PinnedHostKeyPolicy(expected_fp))
        now = datetime.now(timezone.utc).isoformat()
        provenance = f"origo:ssh:agent={agent_id}" if agent_id is not None else "origo:ssh:direct"
        observations: list[NormalizedObservation] = []
        try:
            client.connect(
                hostname=host,
                port=port,
                username=str(credentials.get("username") or ""),
                password=credentials.get("password"),
                timeout=timeout,
                look_for_keys=False,
                allow_agent=False,
            )
            for section, command in ORIGO_READONLY_COMMANDS.items():
                if not is_safe_origo_readonly_command(command):
                    continue
                _stdin, stdout, _stderr = client.exec_command(command, timeout=timeout)
                raw = stdout.read(1024 * 1024).decode("utf-8", errors="replace")
                if section == "mac_table":
                    for row in parse_origo_mac_table(raw):
                        observations.append(NormalizedObservation("fdb_entry", "origo", host, now, provenance, row))
                elif section == "lldp_neighbors":
                    for row in parse_origo_lldp(raw):
                        observations.append(NormalizedObservation("lldp_neighbor", "origo", host, now, provenance, row))
                elif section == "vlans":
                    for row in parse_origo_vlans(raw):
                        observations.append(NormalizedObservation("vlan", "origo", host, now, provenance, row))
                elif section == "poe_status":
                    for row in parse_origo_poe(raw):
                        observations.append(NormalizedObservation("poe_port", "origo", host, now, provenance, row))
                elif section == "system_info" and raw.strip():
                    observations.append(NormalizedObservation("system_info", "origo", host, now, provenance, {"raw": raw.strip()[:2000]}))
        finally:
            client.close()
        return observations

    def collect_readonly(
        self,
        *,
        host: str,
        config: dict[str, Any],
        credentials: dict[str, Any],
        agent_id: int | None = None,
    ) -> CollectionResult:
        ok, err = self.validate_connection({"host": host, **config}, credentials)
        if not ok:
            return CollectionResult(ok=False, error=err)
        transport = str(config.get("transport") or "snmp").lower()
        try:
            if transport == "ssh":
                port = int(config.get("port") or 22)
                obs = self._collect_ssh(host=host, port=port, config=config, credentials=credentials, agent_id=agent_id)
                return CollectionResult(ok=True, observations=obs)
            port = int(config.get("port") or 161)
            provenance = f"origo:snmp:agent={agent_id}" if agent_id is not None else "origo:snmp:direct"
            client = SnmpWalkClient(host=host, port=port, credentials=credentials, timeout_seconds=float(config.get("timeout_seconds") or 4.0))
            obs = _collect_snmp_tables(
                client,
                host=host,
                vendor="origo",
                provenance=provenance,
                include_system=True,
                include_interfaces=True,
                include_fdb=True,
                include_lldp=True,
                include_vlans=True,
                include_poe=True,
            )
            return CollectionResult(ok=True, observations=obs)
        except paramiko.AuthenticationException:
            return CollectionResult(ok=False, error=IntegrationError(code="auth_failed", message="ORIGO SSH authentication failed", retryable=False))
        except paramiko.SSHException as exc:
            return CollectionResult(ok=False, error=IntegrationError(code="ssh_failed", message=redact_secrets(str(exc), credentials), retryable=False))
        except IntegrationError as exc:
            return CollectionResult(ok=False, error=exc)
        except Exception as exc:
            return CollectionResult(
                ok=False,
                error=IntegrationError(code="origo_collection_failed", message=redact_secrets(str(exc), credentials), retryable=True),
            )
