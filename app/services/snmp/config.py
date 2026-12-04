"""Explicit SNMPv3 authPriv configuration; no implicit network access."""
from ipaddress import IPv4Address, IPv4Network
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.security import NetworkPolicyError, enforce_network_policy


class SnmpConfig(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True, extra="forbid")

    enabled: bool = False
    allowed_networks: tuple[IPv4Network, ...] = ()
    username: SecretStr | None = None
    auth_key: SecretStr | None = None
    priv_key: SecretStr | None = None
    port: int = Field(default=161, ge=1, le=65535)
    timeout_seconds: float = Field(default=2, gt=0, le=10)
    deadline_seconds: float = Field(default=30, gt=0, le=120)
    max_rows: int = Field(default=512, ge=1, le=4096)

    @model_validator(mode="after")
    def validate_enabled(self):
        if self.enabled:
            if not self.allowed_networks:
                raise ValueError("SNMP requires an explicit IPv4 allowlist")
            username = self.username.get_secret_value() if self.username else ""
            if not username or len(username.encode("utf-8")) > 32:
                raise ValueError("Invalid SNMPv3 username")
            if any(key is None or len(key.get_secret_value().encode("utf-8")) < 8
                   for key in (self.auth_key, self.priv_key)):
                raise ValueError("SNMPv3 authPriv requires authentication and privacy keys")
            if self.auth_key.get_secret_value() == self.priv_key.get_secret_value():
                raise ValueError("Use distinct authentication and privacy keys")
        return self

    def authorize_target(self, target: str) -> IPv4Address:
        if not self.enabled:
            raise NetworkPolicyError("SNMP collection disabled")
        try:
            address = IPv4Address(target)
        except ValueError:
            raise NetworkPolicyError("SNMP requires an IPv4 literal") from None
        if address.is_multicast or address.is_unspecified or address.is_loopback or address.is_link_local:
            raise NetworkPolicyError("Unsupported SNMP target")
        if not any(address in net and (net.prefixlen >= 31 or address not in
                   (net.network_address, net.broadcast_address)) for net in self.allowed_networks):
            raise NetworkPolicyError("SNMP target outside allowed networks")
        enforce_network_policy(f"{address}/32")
        return address
