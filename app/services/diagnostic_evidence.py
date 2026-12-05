"""Bounded passive diagnostic evidence; no network I/O."""
from datetime import datetime
from math import isfinite
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Freshness = Literal["fresh", "stale", "missing", "future"]
ObservationState = Literal["success", "failure", "unknown"]
MAX_SERVICES = 32
MAX_INCIDENTS_PER_KIND = 32
MAX_TOPOLOGY_ROWS = 32
FRESHNESS_SECONDS = 300


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source: Literal["health_checks", "service_checks"]
    observation_id: int | None = None
    observed_at: datetime | None = None
    freshness: Freshness
    state: ObservationState
    latency_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    latency_upper_bound_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    # Legacy rows do not establish which IP/configuration was probed.
    identity_verified: Literal[False] = False


class ServiceEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    service_id: int
    protocol: Literal["tcp", "http"]
    enabled: bool
    observation: Evidence


class IncidentEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source: Literal["incidents", "service_incidents", "port_incidents"]
    incident_id: int
    subject_id: int
    started_at: datetime
    timestamp_valid: bool
    recorded_status: Literal["open"] = "open"
    current_impact_verified: Literal[False] = False


class IncidentContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    device: list[IncidentEvidence] = Field(max_length=MAX_INCIDENTS_PER_KIND)
    services: list[IncidentEvidence] = Field(max_length=MAX_INCIDENTS_PER_KIND)
    ports: list[IncidentEvidence] = Field(max_length=MAX_INCIDENTS_PER_KIND)
    device_truncated: bool
    services_truncated: bool
    ports_truncated: bool


class InterfaceEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    interface_id: int
    collector: str
    admin_status: str
    oper_status: str
    observed_at: datetime
    freshness: Freshness
    identity_verified: Literal[False] = False


class NeighborEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    observation_id: int
    local_interface_id: int
    protocol: str
    remote_device_uid: UUID | None
    observed_at: datetime
    expires_at: datetime
    freshness: Freshness
    expired: bool
    forwarding_verified: Literal[False] = False


class CollectionEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    run_id: int
    collector: str
    finished_at: datetime
    freshness: Freshness
    outcome: Literal["success", "partial", "error"]
    identity_verified: Literal[False] = False


class TopologyContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    interfaces: list[InterfaceEvidence] = Field(max_length=MAX_TOPOLOGY_ROWS)
    neighbors: list[NeighborEvidence] = Field(max_length=MAX_TOPOLOGY_ROWS)
    collections: list[CollectionEvidence] = Field(max_length=2)
    interfaces_truncated: bool
    neighbors_truncated: bool
    forwarding_verified: Literal[False] = False


def classify_freshness(stamp: datetime, now: datetime) -> Freshness:
    age = (now - stamp).total_seconds()
    return "future" if age < 0 else "stale" if age > FRESHNESS_SECONDS else "fresh"


class PassiveDiagnostics(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    device_uid: UUID
    current_ip: str
    observed_at: datetime
    freshness_seconds: int = FRESHNESS_SECONDS
    mode: Literal["passive"] = "passive"
    network_io: Literal[False] = False
    health: Evidence
    services: list[ServiceEvidence] = Field(max_length=MAX_SERVICES)
    services_truncated: bool
    incidents: IncidentContext
    topology: TopologyContext


def _latency(value):
    return value if value is not None and isfinite(value) and value >= 0 else None


def observation(source, row, now):
    if row is None:
        return Evidence(source=source, freshness="missing", state="unknown")
    freshness = classify_freshness(row.checked_at, now)
    success = {"online"} if source == "health_checks" else {"open", "healthy"}
    failure = {"no_response"} if source == "health_checks" else {
        "closed", "unhealthy", "unreachable", "timeout"}
    state = "unknown"
    if freshness == "fresh":
        if row.status in success:
            state = "success"
        elif row.status in failure:
            state = "failure"
    return Evidence(source=source, observation_id=row.id,
                    observed_at=row.checked_at, freshness=freshness, state=state,
                    latency_ms=_latency(row.latency_ms),
                    latency_upper_bound_ms=_latency(getattr(row, "latency_upper_bound_ms", None)))
