"""Integration SDK v2: ConnectorRegistry, JSON Schema manifests, circuit breaker, rate limiting, and agent negotiation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import threading
from typing import Any, Callable

from app.integrations.sdk import GenericReadOnlyConnector, IntegrationConnector, StubVendorConnector


@dataclass(frozen=True)
class ConnectorManifest:
    vendor: str
    display_name: str
    contract_version: str
    min_agent_version: str
    capabilities: list[str]
    supported_transports: list[str]
    config_schema: dict[str, Any]
    credential_schema: dict[str, Any]
    factory: Callable[[], IntegrationConnector]
    deprecated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "vendor": self.vendor,
            "display_name": self.display_name,
            "contract_version": self.contract_version,
            "min_agent_version": self.min_agent_version,
            "capabilities": list(self.capabilities),
            "supported_transports": list(self.supported_transports),
            "config_schema": self.config_schema,
            "credential_schema": self.credential_schema,
            "deprecated": self.deprecated,
        }


class ConnectorCircuitBreaker:
    """Thread-safe per-connection circuit breaker (closed -> open -> half_open)."""

    def __init__(self, *, failure_threshold: int = 3, recovery_seconds: int = 60) -> None:
        self._lock = threading.Lock()
        self._failure_threshold = failure_threshold
        self._recovery_seconds = recovery_seconds
        self._states: dict[int, dict[str, Any]] = {}

    def reset(self) -> None:
        with self._lock:
            self._states.clear()

    def allow_request(self, connection_id: int, now: datetime | None = None) -> tuple[bool, str]:
        ref = now or datetime.now(timezone.utc)
        with self._lock:
            st = self._states.get(connection_id)
            if not st or st["state"] == "closed":
                return True, "closed"
            if st["state"] == "open":
                if ref >= st["open_until"]:
                    st["state"] = "half_open"
                    return True, "half_open"
                return False, "open"
            return True, st["state"]

    def record_success(self, connection_id: int) -> None:
        with self._lock:
            self._states[connection_id] = {"state": "closed", "failures": 0, "open_until": None}

    def record_failure(self, connection_id: int, now: datetime | None = None) -> str:
        ref = now or datetime.now(timezone.utc)
        with self._lock:
            st = self._states.setdefault(connection_id, {"state": "closed", "failures": 0, "open_until": None})
            st["failures"] += 1
            if st["failures"] >= self._failure_threshold:
                st["state"] = "open"
                st["open_until"] = ref + timedelta(seconds=self._recovery_seconds)
            return str(st["state"])

    def status(self, connection_id: int, now: datetime | None = None) -> dict[str, Any]:
        ref = now or datetime.now(timezone.utc)
        with self._lock:
            st = self._states.get(connection_id)
            if not st:
                return {"state": "closed", "failures": 0, "open_until": None}
            state = st["state"]
            if state == "open" and st["open_until"] and ref >= st["open_until"]:
                state = "half_open"
            return {
                "state": state,
                "failures": st["failures"],
                "open_until": st["open_until"].isoformat() if st["open_until"] else None,
            }


class ConnectorRateLimiter:
    """Sliding 60-second window rate limiter per integration connection."""

    def __init__(self, *, max_per_minute: int = 12) -> None:
        self._lock = threading.Lock()
        self._max_per_minute = max_per_minute
        self._hits: dict[int, list[datetime]] = {}

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def check_and_record(
        self,
        connection_id: int,
        *,
        limit_per_minute: int | None = None,
        now: datetime | None = None,
    ) -> tuple[bool, int]:
        ref = now or datetime.now(timezone.utc)
        cutoff = ref - timedelta(minutes=1)
        cap = limit_per_minute or self._max_per_minute
        with self._lock:
            bucket = [ts for ts in self._hits.get(connection_id, []) if ts > cutoff]
            if len(bucket) >= cap:
                self._hits[connection_id] = bucket
                return False, len(bucket)
            bucket.append(ref)
            self._hits[connection_id] = bucket
            return True, len(bucket)


def _parse_semver(ver: str | None) -> tuple[int, int, int]:
    if not ver:
        return (0, 0, 0)
    parts = []
    for chunk in str(ver).lstrip("v").split(".")[:3]:
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)  # type: ignore[return-value]


def negotiate_agent_capabilities(
    agent_version: str | None,
    capabilities_json: dict[str, Any] | None,
    manifest: ConnectorManifest,
) -> tuple[bool, str | None]:
    """Check agent version and supported_connectors while preserving v2.0-v2.2 agent compatibility."""
    caps = capabilities_json or {}
    if agent_version and _parse_semver(agent_version) < _parse_semver(manifest.min_agent_version):
        return False, f"Agent version {agent_version} < required {manifest.min_agent_version}"
    supported = caps.get("supported_connectors")
    if isinstance(supported, list) and supported:
        if manifest.vendor not in supported:
            return False, f"Agent does not advertise connector '{manifest.vendor}'"
    contract_versions = caps.get("sdk_contract_versions")
    if isinstance(contract_versions, list) and contract_versions:
        major = manifest.contract_version.split(".", 1)[0]
        if not any(str(v).split(".", 1)[0] == major for v in contract_versions):
            return False, f"Incompatible SDK contract major version {manifest.contract_version}"
    return True, None


class ConnectorRegistry:
    """Central registry for versioned read-only Integration SDK v2 connectors."""

    def __init__(self) -> None:
        self._manifests: dict[str, ConnectorManifest] = {}

    def register(self, manifest: ConnectorManifest) -> None:
        self._manifests[manifest.vendor] = manifest

    def unregister(self, vendor: str) -> None:
        self._manifests.pop(vendor, None)

    def get_manifest(self, vendor: str) -> ConnectorManifest | None:
        return self._manifests.get(vendor)

    def list_manifests(self) -> list[ConnectorManifest]:
        return [self._manifests[k] for k in sorted(self._manifests)]

    def create_connector(self, vendor: str) -> IntegrationConnector:
        manifest = self._manifests.get(vendor)
        if manifest is None:
            return GenericReadOnlyConnector()
        return manifest.factory()


def _build_default_registry() -> ConnectorRegistry:
    reg = ConnectorRegistry()
    reg.register(
        ConnectorManifest(
            vendor="mikrotik",
            display_name="MikroTik RouterOS v7",
            contract_version="2.0.0",
            min_agent_version="2.0.0",
            capabilities=["dhcp_leases", "arp_table", "bridge_hosts", "interfaces", "vlans"],
            supported_transports=["ssh", "rest"],
            config_schema={
                "type": "object",
                "properties": {
                    "transport": {"type": "string", "title": "Transport", "enum": ["ssh", "rest"], "default": "ssh"},
                    "ssh_port": {"type": "integer", "title": "SSH Port", "default": 22, "minimum": 1, "maximum": 65535},
                    "verify_tls": {"type": "boolean", "title": "Verify TLS", "default": True},
                },
            },
            credential_schema={
                "type": "object",
                "properties": {
                    "username": {"type": "string", "title": "Read-only Username"},
                    "password": {"type": "string", "title": "Password", "format": "password"},
                },
            },
            factory=lambda: __import__("app.integrations.mikrotik", fromlist=["MikroTikConnector"]).MikroTikConnector(),
        )
    )
    reg.register(
        ConnectorManifest(
            vendor="origo",
            display_name="ORIGO Managed Switch",
            contract_version="2.0.0",
            min_agent_version="2.0.0",
            capabilities=["fdb", "lldp_neighbors", "port_mapping", "vlans", "poe_status"],
            supported_transports=["ssh", "snmp"],
            config_schema={
                "type": "object",
                "properties": {
                    "transport": {"type": "string", "title": "Transport", "enum": ["ssh", "snmp"], "default": "ssh"},
                    "snmp_version": {"type": "string", "title": "SNMP Version", "enum": ["2c", "3"], "default": "2c"},
                },
            },
            credential_schema={
                "type": "object",
                "properties": {
                    "username": {"type": "string", "title": "Username"},
                    "password": {"type": "string", "title": "Password / Community", "format": "password"},
                },
            },
            factory=lambda: __import__("app.integrations.network_collectors", fromlist=["OrigoConnector"]).OrigoConnector(),
        )
    )
    reg.register(
        ConnectorManifest(
            vendor="cudy",
            display_name="Cudy Access Point / Controller",
            contract_version="2.0.0",
            min_agent_version="2.0.0",
            capabilities=["ap_inventory", "firmware", "ssids", "vlans", "client_isolation"],
            supported_transports=["readonly"],
            config_schema={
                "type": "object",
                "properties": {
                    "poll_clients": {"type": "boolean", "title": "Collect Client Counts", "default": True},
                },
            },
            credential_schema={
                "type": "object",
                "properties": {
                    "token": {"type": "string", "title": "Read-only Token", "format": "password"},
                },
            },
            factory=lambda: StubVendorConnector("cudy", ["ap_inventory", "firmware", "ssids", "vlans", "client_isolation"]),
        )
    )
    for vendor_id, display, cls_name, caps in (
        ("snmp", "Generic SNMP Collector", "SnmpSdkConnector", ["sys_info", "if_mib", "bridge_mib", "lldp_mib"]),
        ("lldp", "LLDP Neighbor Collector", "LldpSdkConnector", ["lldp_neighbors", "chassis_id", "port_id"]),
        ("fdb", "FDB MAC Table Collector", "FdbSdkConnector", ["mac_table", "vlan_mac_mapping"]),
    ):
        reg.register(
            ConnectorManifest(
                vendor=vendor_id,
                display_name=display,
                contract_version="2.0.0",
                min_agent_version="2.0.0",
                capabilities=caps,
                supported_transports=["snmp", "ssh"],
                config_schema={
                    "type": "object",
                    "properties": {
                        "timeout_seconds": {"type": "integer", "title": "Timeout (s)", "default": 10, "minimum": 1, "maximum": 60},
                    },
                },
                credential_schema={
                    "type": "object",
                    "properties": {
                        "community": {"type": "string", "title": "SNMP Community", "format": "password"},
                    },
                },
                factory=lambda c=cls_name: getattr(__import__("app.integrations.network_collectors", fromlist=[c]), c)(),
            )
        )
    reg.register(
        ConnectorManifest(
            vendor="generic",
            display_name="Generic Read-Only Reference",
            contract_version="2.0.0",
            min_agent_version="2.0.0",
            capabilities=["readonly_metadata", "health_observation", "provenance_tracking"],
            supported_transports=["readonly"],
            config_schema={
                "type": "object",
                "properties": {
                    "require_credentials": {"type": "boolean", "title": "Require Credentials", "default": False},
                },
            },
            credential_schema={
                "type": "object",
                "properties": {
                    "username": {"type": "string", "title": "Username"},
                    "password": {"type": "string", "title": "Secret", "format": "password"},
                },
            },
            factory=GenericReadOnlyConnector,
        )
    )
    return reg


connector_registry = _build_default_registry()
circuit_breaker = ConnectorCircuitBreaker()
connector_rate_limiter = ConnectorRateLimiter()
