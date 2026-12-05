"""Read-only monitoring candidate queries shared by preview and future executor.

These statements do not lock or delete. Apply must separately lock the
parent identities, re-evaluate eligibility and coordinate concurrent writers.
"""
from sqlalchemy import select, tuple_, or_, and_
from sqlalchemy.orm import aliased

from app.config import settings
from app.models.device import Device
from app.models.health_check import HealthCheck
from app.models.service import Service
from app.models.service_check import ServiceCheck
from app.models.incident import Incident
from app.models.service_incident import ServiceIncident
from app.models.interface_sample import InterfaceSample
from app.models.topology import NetworkInterface, CollectionRun
from app.models.port_alert import PortAlertRuleRecord, PortIncident
from app.services.retention_policy import DatasetPolicy, MAX_BATCH

MONITORING_DATASETS = frozenset(("health_checks", "service_checks", "interface_samples", "collection_runs"))


def _has_newer(model, subject, stamp, keep, now):
    """Existence of the Nth newer row; no unbounded count or window sort."""
    newer = aliased(model)
    newer_stamp = getattr(newer, stamp)
    return select(newer.id).where(
        getattr(newer, subject) == getattr(model, subject),
        tuple_(newer_stamp, newer.id) > tuple_(getattr(model, stamp), model.id),
        newer_stamp <= now,
    ).order_by(newer_stamp.desc(), newer.id.desc()).offset(keep - 1).limit(1).correlate(model).exists()


def _collection_has_newer(model, keep, now):
    """Preserve both timestamp and insertion-order floors per collector."""
    newer = aliased(model)
    predicates = (newer.device_id == model.device_id,
                  newer.collector == model.collector,
                  newer.finished_at <= now)
    by_time = select(newer.id).where(*predicates,
        tuple_(newer.finished_at, newer.id) > tuple_(model.finished_at, model.id)
    ).order_by(newer.finished_at.desc(), newer.id.desc()).offset(keep-1).limit(1).correlate(model).exists()
    by_id = select(newer.id).where(*predicates, newer.id > model.id
    ).order_by(newer.id.desc()).offset(keep-1).limit(1).correlate(model).exists()
    return and_(by_time, by_id)


def _open_incident(model, subject, identity):
    # Unknown incident states are conservatively protected as well.
    return select(model.id).where(
        getattr(model, subject) == identity,
        or_(model.status != "resolved", model.resolved_at.is_(None)),
    ).exists()


def monitoring_candidates(policy: DatasetPolicy, *, now, batch_size: int):
    """Return bounded oldest-first (row ID, parent ID) candidates.

    Use a single database snapshot and server-derived UTC time for preview.
    Future observations never count toward the protected latest-N floor.
    """
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH:
        raise ValueError("Invalid retention batch size")
    cutoff = policy.cutoff(now)
    keep = policy.keep_latest
    if policy.dataset == "health_checks":
        model, subject, stamp = HealthCheck, "device_id", "checked_at"
        keep = max(keep, settings.incident_failure_threshold)
        protected = _open_incident(Incident, "device_id", model.device_id)
        stmt = select(model.id, model.device_id).join(Device, Device.id == model.device_id)
    elif policy.dataset == "service_checks":
        model, subject, stamp = ServiceCheck, "service_id", "checked_at"
        keep = max(keep, settings.service_incident_failure_threshold)
        protected = or_(_open_incident(ServiceIncident, "service_id", model.service_id),
                        _open_incident(Incident, "device_id", Service.device_id))
        stmt = select(model.id, model.service_id).join(Service, Service.id == model.service_id)
    elif policy.dataset == "interface_samples":
        model, subject, stamp = InterfaceSample, "interface_id", "collected_at"
        # Deliberately keep ALL samples for interfaces with enabled rules or
        # unresolved port incidents. Cursor protection requires writer
        # coordination; do not infer safety from age or cursor alone.
        rule = PortAlertRuleRecord
        matching_rule = and_(rule.device_uid == Device.device_uid,
                             rule.collector == NetworkInterface.collector,
                             rule.interface_key == NetworkInterface.interface_key)
        protected = or_(
            _open_incident(Incident, "device_id", Device.id),
            select(rule.id).where(matching_rule, or_(rule.enabled.is_(True),
                select(PortIncident.id).where(PortIncident.rule_id == rule.id,
                    or_(PortIncident.status != "resolved", PortIncident.resolved_at.is_(None))
                ).correlate(rule).exists())).correlate(Device, NetworkInterface).exists(),
        )
        stmt = select(model.id, model.interface_id).join(
            NetworkInterface, NetworkInterface.id == model.interface_id).join(
            Device, Device.id == NetworkInterface.device_id)
    elif policy.dataset == "collection_runs":
        model, subject, stamp = CollectionRun, "device_id", "finished_at"
        protected = or_(_open_incident(Incident, "device_id", model.device_id),
                        model.outcome.not_in(("success", "partial", "error")),
                        model.finished_at < model.started_at)
        stmt = select(model.id, model.device_id).join(Device, Device.id == model.device_id)
    else:
        raise ValueError("Unsupported monitoring retention dataset")
    timestamp = getattr(model, stamp)
    return stmt.where(timestamp < cutoff, ~protected,
                      (_collection_has_newer(model, keep, now)
                       if policy.dataset == "collection_runs" else
                       _has_newer(model, subject, stamp, keep, now))
                      ).order_by(timestamp, model.id).limit(batch_size)
