"""Deployment-managed retention policy; loading never mutates data."""
import json
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Dataset = Literal["health_checks", "service_checks", "interface_samples",
                  "collection_runs", "device_incidents", "service_incidents",
                  "port_incidents", "configuration_archives", "backup_attempts",
                  "maintenance_history", "diagnostic_runs"]
DEFAULTS = {
    "health_checks": (30, 100),
    "service_checks": (30, 100),
    "interface_samples": (30, 512),
    "collection_runs": (30, 10),
    "device_incidents": (180, 0),
    "service_incidents": (180, 0),
    "port_incidents": (180, 0),
    "configuration_archives": (90, 10),
    "backup_attempts": (90, 0),
    "maintenance_history": (180, 0),
    "diagnostic_runs": (30, 0),
}
# Only categories with passing destructive-path tests are eligible.
SUPPORTED_APPLY = frozenset({"health_checks", "service_checks", "collection_runs",
                             "device_incidents", "service_incidents"})
MAX_BATCH = 500


class DatasetPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    dataset: Dataset
    retention_days: int = Field(ge=1, le=3650, strict=True)
    keep_latest: int = Field(default=0, ge=0, le=10000, strict=True)

    @model_validator(mode="after")
    def minimum_protection(self):
        days, keep = DEFAULTS[self.dataset]
        # Longer retention and larger floors are allowed; weakening the
        # reviewed minimums requires a deliberate future design revision.
        if self.retention_days < days or self.keep_latest < keep:
            raise ValueError("Retention below safety minimum")
        return self

    def cutoff(self, now: datetime) -> datetime:
        if now.utcoffset() is None:
            raise ValueError("Timezone-aware timestamp required")
        return now.astimezone(timezone.utc) - timedelta(days=self.retention_days)


class RetentionPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    enabled: bool = Field(default=False, strict=True)
    mode: Literal["dry_run", "apply"] = "dry_run"
    confirm_irreversible_deletion: bool = Field(default=False, strict=True)
    interval_seconds: int = Field(default=3600, ge=60, le=86400, strict=True)
    batch_size: int = Field(default=100, ge=1, le=MAX_BATCH, strict=True)
    datasets: tuple[DatasetPolicy, ...] = Field(default=(), max_length=len(DEFAULTS))

    @model_validator(mode="after")
    def validate_policy(self):
        names = [item.dataset for item in self.datasets]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate retention dataset")
        if self.enabled and not names:
            raise ValueError("Enabled retention requires explicit datasets")
        if self.mode == "apply":
            if not self.enabled or not self.confirm_irreversible_deletion:
                raise ValueError("Apply requires explicit deletion confirmation")
            if not set(names).issubset(SUPPORTED_APPLY):
                raise ValueError("Dataset not supported for apply")
        elif self.confirm_irreversible_deletion:
            raise ValueError("Deletion confirmation only valid in apply mode")
        return self


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate configuration key")
        result[key] = value
    return result


def load_retention_policy(raw: str, *, api_auth_enabled: bool) -> RetentionPolicy:
    try:
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > 16384:
            raise ValueError
        policy = RetentionPolicy.model_validate(json.loads(raw, object_pairs_hook=_unique_pairs))
        if policy.enabled and not api_auth_enabled:
            raise ValueError
        return policy
    except (ValueError, TypeError, RecursionError):
        raise ValueError("Invalid retention policy") from None
