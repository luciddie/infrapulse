"""Deterministic hypotheses derived exclusively from recorded passive evidence."""
from typing import Literal
from uuid import UUID
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.services.diagnostic_evidence import PassiveDiagnostics, Evidence


class EvidenceRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source: Literal["health_checks", "service_checks", "network_interfaces", "incidents", "service_incidents", "port_incidents"]
    observation_id: int


class Hypothesis(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    code: Literal["icmp_filtering_possible", "service_issue_possible",
                  "interface_issue_possible", "concurrent_incidents_possible"]
    evidence: list[EvidenceRef] = Field(min_length=1, max_length=2)
    alternatives: list[str]
    limitations: list[str]
    root_cause_confirmed: Literal[False] = False


class CorrelationResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    device_uid: UUID
    observed_at: datetime
    hypotheses: list[Hypothesis] = Field(max_length=16)
    missing_evidence: list[str]
    truncated: bool
    network_io: Literal[False] = False


def _usable(e: Evidence) -> bool:
    return (e.freshness == "fresh" and e.state != "unknown"
            and e.observation_id is not None and e.observed_at is not None)


def correlate(snapshot: PassiveDiagnostics) -> CorrelationResult:
    hypotheses = []
    missing = []
    health = snapshot.health
    if not _usable(health):
        missing.append("fresh_icmp_observation")
    if not any(s.enabled and _usable(s.observation) for s in snapshot.services):
        missing.append("fresh_enabled_service_observation")
    if not any(i.freshness == "fresh" for i in snapshot.topology.interfaces):
        missing.append("fresh_interface_observation")
    for service in sorted(snapshot.services, key=lambda s: s.service_id):
        obs = service.observation
        if not service.enabled or not _usable(health) or not _usable(obs):
            continue
        if abs((health.observed_at - obs.observed_at).total_seconds()) > 60:
            continue
        refs = [EvidenceRef(source=health.source, observation_id=health.observation_id),
                EvidenceRef(source=obs.source, observation_id=obs.observation_id)]
        if health.state == "failure" and obs.state == "success":
            hypotheses.append(Hypothesis(
                code="icmp_filtering_possible", evidence=refs,
                alternatives=["transient_packet_loss", "historical_target_mismatch"],
                limitations=["legacy_identity_unverified", "icmp_policy_unverified"]))
        elif health.state == "success" and obs.state == "failure":
            hypotheses.append(Hypothesis(
                code="service_issue_possible", evidence=refs,
                alternatives=["service_path_filtering", "transient_failure"],
                limitations=["legacy_identity_unverified", "application_state_unverified"]))
    for interface in sorted(snapshot.topology.interfaces, key=lambda i: i.interface_id):
        if (interface.freshness == "fresh"
                and interface.admin_status.lower() == "up"
                and interface.oper_status.lower() == "down"):
            hypotheses.append(Hypothesis(
                code="interface_issue_possible",
                evidence=[EvidenceRef(source="network_interfaces", observation_id=interface.interface_id)],
                alternatives=["disconnected_peer", "unused_port", "transient_link_change"],
                limitations=["forwarding_path_unverified", "physical_identity_unverified"]))
    # Recorded open incidents are context, not proof of ongoing impact.
    # Require two different incident categories with comparable recent starts.
    groups = (snapshot.incidents.device, snapshot.incidents.services,
              snapshot.incidents.ports)
    recent = [
        sorted((i for i in group if i.timestamp_valid
                and 0 <= (snapshot.observed_at - i.started_at).total_seconds() <= 300),
               key=lambda i: (i.started_at, i.incident_id), reverse=True)
        for group in groups
    ]
    for index, group in enumerate(recent):
        for other_group in recent[index + 1:]:
            pairs = [(a, b) for a in group for b in other_group
                     if abs((a.started_at - b.started_at).total_seconds()) <= 60]
            if not pairs:
                continue
            a, b = min(pairs, key=lambda pair: (
                abs((pair[0].started_at - pair[1].started_at).total_seconds()),
                pair[0].incident_id, pair[1].incident_id))
            hypotheses.append(Hypothesis(
                code="concurrent_incidents_possible",
                evidence=[EvidenceRef(source=a.source, observation_id=a.incident_id),
                          EvidenceRef(source=b.source, observation_id=b.incident_id)],
                alternatives=["independent_failures", "monitoring_timing_coincidence"],
                limitations=["current_impact_unverified", "shared_cause_unverified",
                             "forwarding_path_unverified"]))
    return CorrelationResult(device_uid=snapshot.device_uid,
                             observed_at=snapshot.observed_at,
                             hypotheses=hypotheses[:16], missing_evidence=missing,
                             truncated=(len(hypotheses) > 16 or snapshot.services_truncated
                                        or snapshot.topology.interfaces_truncated
                                        or snapshot.incidents.device_truncated
                                        or snapshot.incidents.services_truncated
                                        or snapshot.incidents.ports_truncated))
