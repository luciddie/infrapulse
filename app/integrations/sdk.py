"""Universal Integration SDK interfaces, normalized observations, and retry contracts."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    backoff_seconds: int = 10


@dataclass(frozen=True)
class IntegrationError:
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "details": self.details,
        }


@dataclass(frozen=True)
class NormalizedObservation:
    kind: str  # e.g. device, interface, lldp_neighbor, fdb_entry, vlan, dhcp_lease
    source_vendor: str
    source_host: str
    observed_at: str
    provenance: str
    data: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "source_vendor": self.source_vendor,
            "source_host": self.source_host,
            "observed_at": self.observed_at,
            "provenance": self.provenance,
            "data": self.data,
        }


@dataclass
class CollectionResult:
    ok: bool
    observations: list[NormalizedObservation] = field(default_factory=list)
    error: IntegrationError | None = None
    collected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class IntegrationConnector(ABC):
    """Base contract for read-only vendor connectors (MikroTik, ORIGO, Cudy, SNMP, LLDP, FDB)."""

    vendor: str = "generic"

    @abstractmethod
    def validate_connection(self, config: dict[str, Any], credentials: dict[str, Any]) -> tuple[bool, IntegrationError | None]:
        """Validate configuration and credentials without mutating target device state."""

    @abstractmethod
    def discover_capabilities(self, config: dict[str, Any], credentials: dict[str, Any]) -> list[str]:
        """Return supported read-only capability identifiers."""

    @abstractmethod
    def collect_readonly(
        self,
        *,
        host: str,
        config: dict[str, Any],
        credentials: dict[str, Any],
        agent_id: int | None = None,
    ) -> CollectionResult:
        """Collect raw read-only data and return normalized observations with provenance."""


class GenericReadOnlyConnector(IntegrationConnector):
    """Reference SDK connector demonstrating configuration, capabilities, and normalized provenance."""

    vendor = "generic"

    def validate_connection(self, config: dict[str, Any], credentials: dict[str, Any]) -> tuple[bool, IntegrationError | None]:
        host = str(config.get("host") or "").strip()
        if not host:
            return False, IntegrationError(code="invalid_config", message="Host is required", retryable=False)
        if config.get("require_credentials") and not credentials:
            return False, IntegrationError(code="missing_credentials", message="Read-only credentials required", retryable=False)
        return True, None

    def discover_capabilities(self, config: dict[str, Any], credentials: dict[str, Any]) -> list[str]:
        return ["readonly_metadata", "health_observation", "provenance_tracking"]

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
        now = datetime.now(timezone.utc).isoformat()
        obs = NormalizedObservation(
            kind="collector_heartbeat",
            source_vendor=self.vendor,
            source_host=host,
            observed_at=now,
            provenance=f"sdk:{self.vendor}:agent={agent_id}" if agent_id else f"sdk:{self.vendor}:direct",
            data={"readonly": True, "has_credentials": bool(credentials)},
        )
        return CollectionResult(ok=True, observations=[obs], collected_at=now)


class StubVendorConnector(GenericReadOnlyConnector):
    """Unconfigured/read-only placeholder for vendor-specific collectors implemented in Phase 2."""

    def __init__(self, vendor_name: str, capabilities: list[str]) -> None:
        self.vendor = vendor_name
        self._capabilities = capabilities

    def discover_capabilities(self, config: dict[str, Any], credentials: dict[str, Any]) -> list[str]:
        return list(self._capabilities)

    def validate_connection(self, config: dict[str, Any], credentials: dict[str, Any]) -> tuple[bool, IntegrationError | None]:
        ok, err = super().validate_connection(config, credentials)
        if not ok:
            return ok, err
        if not credentials and self.vendor in {"mikrotik", "origo", "snmp"}:
            return False, IntegrationError(
                code="credentials_required",
                message=f"{self.vendor} live collection requires read-only credentials",
                retryable=False,
            )
        return True, None


CONNECTOR_REGISTRY: dict[str, IntegrationConnector] = {
    "generic": GenericReadOnlyConnector(),
    "mikrotik": StubVendorConnector("mikrotik", ["dhcp_leases", "arp_table", "bridge_hosts", "interfaces", "vlans"]),
    "origo": StubVendorConnector("origo", ["fdb", "lldp_neighbors", "port_mapping", "vlans", "poe_status"]),
    "cudy": StubVendorConnector("cudy", ["ap_inventory", "firmware", "ssids", "vlans", "client_isolation"]),
    "snmp": StubVendorConnector("snmp", ["sys_info", "if_mib", "bridge_mib", "lldp_mib"]),
    "lldp": StubVendorConnector("lldp", ["lldp_neighbors", "chassis_id", "port_id"]),
    "fdb": StubVendorConnector("fdb", ["mac_table", "vlan_mac_mapping"]),
}


def get_connector(vendor: str) -> IntegrationConnector:
    if vendor == "mikrotik":
        from app.integrations.mikrotik import MikroTikConnector
        return MikroTikConnector()
    if vendor in {"origo", "snmp", "lldp", "fdb"}:
        from app.integrations.network_collectors import (
            FdbSdkConnector,
            LldpSdkConnector,
            OrigoConnector,
            SnmpSdkConnector,
        )
        mapping: dict[str, IntegrationConnector] = {
            "origo": OrigoConnector(),
            "snmp": SnmpSdkConnector(),
            "lldp": LldpSdkConnector(),
            "fdb": FdbSdkConnector(),
        }
        return mapping[vendor]
    return CONNECTOR_REGISTRY.get(vendor, CONNECTOR_REGISTRY["generic"])
