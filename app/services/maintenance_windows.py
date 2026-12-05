"""Validation and time semantics for immutable maintenance windows."""
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_DURATION = timedelta(days=7)
MAX_FUTURE = timedelta(days=90)
MAX_TARGETS = 256
MAX_PENDING = 128
MAX_WINDOWS = 4096


def utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Timezone-aware timestamp required")
    return value.astimezone(timezone.utc)


class MaintenanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    target_type: Literal["device", "group"]
    device_uid: UUID | None = None
    group_id: int | None = Field(default=None, ge=1, le=2147483647, strict=True)
    # Null means start immediately at server-side creation time.
    starts_at: datetime | None = None
    ends_at: datetime
    reason: str = Field(min_length=1, max_length=255, strict=True)

    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def reject_numeric_time(cls, value):
        if value is not None and not isinstance(value, (str, datetime)):
            raise ValueError("Timestamp must be an ISO datetime")
        if isinstance(value, str) and ("T" not in value and " " not in value):
            raise ValueError("Timestamp must be an ISO datetime")
        return value

    @field_validator("starts_at", "ends_at")
    @classmethod
    def aware(cls, value):
        return utc(value) if value is not None else None

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value):
        if not value.isprintable() or not value.strip():
            raise ValueError("Invalid maintenance reason")
        return value.strip()

    @model_validator(mode="after")
    def scope(self):
        if self.target_type == "device":
            valid = self.device_uid is not None and self.group_id is None
        else:
            valid = self.group_id is not None and self.device_uid is None
        if not valid:
            raise ValueError("Select exactly one maintenance target")
        return self


def validated_interval(request: MaintenanceRequest, now: datetime):
    now = utc(now)
    start = request.starts_at if request.starts_at is not None else now
    end = request.ends_at
    if start < now or start - now > MAX_FUTURE or not timedelta(0) < end - start <= MAX_DURATION:
        raise ValueError("Invalid maintenance interval")
    return start, end


def window_state(window, now: datetime) -> str:
    now = utc(now)
    if window.cancelled_at is not None and window.cancelled_at <= now:
        return "cancelled"
    if now < window.starts_at:
        return "scheduled"
    return "active" if now < window.ends_at else "ended"


def covers(window, instant: datetime) -> bool:
    instant = utc(instant)
    return (window.starts_at <= instant < window.ends_at
            and (window.cancelled_at is None or instant < window.cancelled_at))
