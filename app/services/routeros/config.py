"""Explicit operator configuration for RouterOS HTTPS REST."""
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.security import NetworkPolicyError, enforce_network_policy


class RouterOsConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    enabled: bool = False
    allowed_networks: tuple[IPv4Network, ...] = ()
    username: SecretStr | None = None
    password: SecretStr | None = None
    ca_file: Path | None = None
    port: int = Field(default=443, ge=1, le=65535)
    timeout_seconds: float = Field(default=5, gt=0, le=30)
    deadline_seconds: float = Field(default=30, gt=0, le=120)
    max_rows: int = Field(default=512, ge=1, le=4096)
    max_response_bytes: int = Field(default=1048576, ge=1024, le=8388608)

    @model_validator(mode="after")
    def validate_enabled(self):
        if self.enabled:
            if not self.allowed_networks:
                raise ValueError("RouterOS requires an explicit IPv4 allowlist")
            user = self.username.get_secret_value() if self.username else ""
            password = self.password.get_secret_value() if self.password else ""
            if not user or ":" in user or not user.isprintable() or not password:
                raise ValueError("RouterOS requires valid credentials")
        return self

    def authorize_target(self, target: str) -> IPv4Address:
        if not self.enabled:
            raise NetworkPolicyError("RouterOS collection disabled")
        try:
            address = IPv4Address(target)
        except ValueError:
            raise NetworkPolicyError("RouterOS requires an IPv4 literal") from None
        if address.is_multicast or address.is_unspecified or address.is_loopback or address.is_link_local:
            raise NetworkPolicyError("Unsupported RouterOS target")
        if not any(address in net and (net.prefixlen >= 31 or address not in
                   (net.network_address, net.broadcast_address)) for net in self.allowed_networks):
            raise NetworkPolicyError("RouterOS target outside allowed networks")
        enforce_network_policy(f"{address}/32")
        return address
