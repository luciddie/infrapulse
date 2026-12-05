"""Deployment-managed VLAN targets; never load credentials from HTTP."""
import os
from ipaddress import IPv4Address
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.routeros.config import RouterOsConfig


class VlanProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    device_uid: UUID
    expected_ip: IPv4Address
    secret_ref: str = Field(pattern=r"^INFRAPULSE_VLAN_SECRET_[A-Z0-9_]{1,64}$")
    interval_seconds: int = Field(default=900, ge=60, le=86400, strict=True)


class VlanProfiles(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    enabled: bool = Field(default=False, strict=True)
    targets: tuple[VlanProfile, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def unique_targets(self):
        if self.enabled and not self.targets:
            raise ValueError("Enabled VLAN inventory requires explicit targets")
        if (len({p.device_uid for p in self.targets}) != len(self.targets)
                or len({p.expected_ip for p in self.targets}) != len(self.targets)):
            raise ValueError("Duplicate VLAN target")
        return self


def load_vlan_profiles(raw):
    try:
        if len(raw.encode("utf-8")) > 65536:
            raise ValueError
        return VlanProfiles.model_validate_json(raw)
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid VLAN profiles") from None


def resolve_vlan_profiles(profiles, *, environ=None):
    if not profiles.enabled:
        return ()
    source = os.environ if environ is None else environ
    try:
        resolved = []
        for profile in profiles.targets:
            raw = source[profile.secret_ref]
            if len(raw.encode("utf-8")) > 65536:
                raise ValueError
            config = RouterOsConfig.model_validate_json(raw)
            config.authorize_target(str(profile.expected_ip))
            resolved.append((profile, config))
        return tuple(resolved)
    except Exception:
        raise ValueError("Invalid or unauthorized VLAN configuration") from None
