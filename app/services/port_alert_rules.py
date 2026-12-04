"""Immutable operator rules; no network or database operations."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PortAlertRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    device_uid: UUID
    collector: Literal["snmp", "routeros"]
    interface_key: str = Field(min_length=1, max_length=128)
    expected_name: str = Field(min_length=1, max_length=255)
    expected_mac: str | None = Field(default=None, pattern=r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
    kind: Literal["link_down", "flapping", "utilization", "errors", "discards"]
    enabled: bool = False
    max_gap_seconds: int = Field(default=900, ge=1, le=3600, strict=True)
    consecutive: int | None = Field(default=None, ge=2, le=20, strict=True)
    flap_window_seconds: int = Field(default=600, ge=60, le=3600, strict=True)
    flap_threshold: int = Field(default=4, ge=2, le=100, strict=True)
    open_threshold: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    recovery_threshold: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    allow_estimated: bool = False

    @model_validator(mode="after")
    def thresholds(self):
        if self.kind in ("link_down", "flapping"):
            if self.open_threshold is not None or self.recovery_threshold is not None:
                raise ValueError("Rate thresholds do not apply to link rules")
        else:
            high, low = self.high, self.low
            if high is None or low is None or low >= high:
                raise ValueError("Explicit rate thresholds with hysteresis required")
            if self.kind == "utilization" and high > 100:
                raise ValueError("Utilization threshold exceeds 100 percent")
        return self

    @property
    def high(self):
        return 85.0 if self.kind == "utilization" and self.open_threshold is None else self.open_threshold

    @property
    def low(self):
        return 70.0 if self.kind == "utilization" and self.recovery_threshold is None else self.recovery_threshold

    @property
    def streak_length(self):
        return self.consecutive or (2 if self.kind == "link_down" else 3)
