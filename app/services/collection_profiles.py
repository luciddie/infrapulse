"""Deployment-managed scheduler profiles. No network I/O during loading."""
import json
import os
from collections.abc import Mapping
from ipaddress import IPv4Address
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.snmp.config import SnmpConfig
from app.services.routeros.config import RouterOsConfig


class CollectionProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    device_uid: UUID
    expected_ip: IPv4Address
    collector: Literal["snmp", "routeros"]
    secret_ref: str = Field(pattern=r"^INFRAPULSE_COLLECTION_SECRET_[A-Z0-9_]{1,64}$")
    interval_seconds: int = Field(default=300, ge=60, le=86400, strict=True)
    include_counters: bool = True


class CollectionProfiles(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    enabled: bool = False
    targets: tuple[CollectionProfile, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def unique_targets(self):
        if self.enabled and not self.targets:
            raise ValueError("Enabled scheduler requires explicit targets")
        keys = [(p.device_uid, p.collector) for p in self.targets]
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate collection target")
        addresses = {}
        for profile in self.targets:
            previous = addresses.setdefault(profile.expected_ip, profile.device_uid)
            if previous != profile.device_uid:
                raise ValueError("Conflicting device identity for address")
        return self


def load_profiles(raw: str) -> CollectionProfiles:
    """Reject invalid configuration without propagating input-bearing errors."""
    try:
        if len(raw.encode("utf-8")) > 65536:
            raise ValueError("Configuration too large")
        return CollectionProfiles.model_validate_json(raw)
    except (ValueError, TypeError):
        raise ValueError("Invalid collection profiles") from None


def load_collector_config(profile: CollectionProfile,
                          environ: Mapping[str, str] | None = None) -> SnmpConfig | RouterOsConfig:
    """Resolve only a namespaced secret reference, never arbitrary env names."""
    source = os.environ if environ is None else environ
    try:
        raw = source[profile.secret_ref]
        if len(raw.encode("utf-8")) > 65536:
            raise ValueError("Secret too large")
        data = json.loads(raw)
        model = SnmpConfig if profile.collector == "snmp" else RouterOsConfig
        config = model.model_validate(data)
        config.authorize_target(str(profile.expected_ip))
        return config
    except Exception:
        # Do not expose JSON, validation inputs, credentials or secret names.
        raise ValueError("Invalid or unauthorized collector configuration") from None


def resolve_profiles(profiles: CollectionProfiles,
                     environ: Mapping[str, str] | None = None):
    """Validate all enabled targets before dispatch; disabled reads no secrets."""
    if not profiles.enabled:
        return ()
    return tuple((profile, load_collector_config(profile, environ)) for profile in profiles.targets)
