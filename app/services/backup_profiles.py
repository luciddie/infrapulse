"""Deployment-managed configuration capture targets."""
import os
from ipaddress import IPv4Address
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.routeros.config import RouterOsConfig
from app.services.backup_crypto import load_keyring


class BackupProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    device_uid: UUID
    expected_ip: IPv4Address
    secret_ref: str = Field(pattern=r"^INFRAPULSE_BACKUP_SECRET_[A-Z0-9_]{1,64}$")
    interval_seconds: int = Field(default=86400, ge=3600, le=2592000, strict=True)


class BackupProfiles(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    enabled: bool = Field(default=False, strict=True)
    targets: tuple[BackupProfile, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def unique_targets(self):
        if self.enabled and not self.targets:
            raise ValueError("Enabled backup requires explicit targets")
        if (len({p.device_uid for p in self.targets}) != len(self.targets)
                or len({p.expected_ip for p in self.targets}) != len(self.targets)):
            raise ValueError("Duplicate backup target")
        return self


def load_backup_profiles(raw):
    try:
        if len(raw.encode("utf-8")) > 65536:
            raise ValueError
        return BackupProfiles.model_validate_json(raw)
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid backup profiles") from None


def resolve_backup_profiles(profiles, raw_keyring, *, environ=None):
    if not profiles.enabled:
        return (), None
    source = os.environ if environ is None else environ
    try:
        keyring = load_keyring(raw_keyring)
        resolved = []
        for profile in profiles.targets:
            raw = source[profile.secret_ref]
            if len(raw.encode("utf-8")) > 65536:
                raise ValueError
            config = RouterOsConfig.model_validate_json(raw)
            config.authorize_target(str(profile.expected_ip))
            resolved.append((profile, config))
        return tuple(resolved), keyring
    except Exception:
        raise ValueError("Invalid or unauthorized backup configuration") from None
