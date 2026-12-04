"""Transactional port alert persistence. Callers own the transaction."""
from datetime import datetime
from math import isfinite

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.port_alert import PortAlertRuleRecord, PortIncident
from app.services.port_alert_rules import PortAlertRule
from app.services.port_alert_engine import AlertDecision


def create_rule(db: Session, rule: PortAlertRule) -> PortAlertRuleRecord:
    """Create an explicit rule, normalizing effective threshold defaults."""
    values = rule.model_dump()
    values.update(open_threshold=rule.high, recovery_threshold=rule.low,
                  consecutive=rule.streak_length)
    row = PortAlertRuleRecord(**values)
    db.add(row)
    db.flush()
    return row


def lock_rule(db: Session, rule_id: int) -> PortAlertRuleRecord | None:
    return db.scalar(select(PortAlertRuleRecord)
                     .where(PortAlertRuleRecord.id == rule_id)
                     .with_for_update().execution_options(populate_existing=True))


def get_open_incident(db: Session, rule_id: int) -> PortIncident | None:
    return db.scalar(select(PortIncident).where(
        PortIncident.rule_id == rule_id, PortIncident.status == "open"))


def rule_definition(row: PortAlertRuleRecord) -> PortAlertRule:
    return PortAlertRule.model_validate({
        name: getattr(row, name) for name in PortAlertRule.model_fields
    })


def apply_decision(db: Session, rule_id: int, decision: AlertDecision, *,
                   expected_cursor: datetime | None) -> PortIncident | None:
    """Apply a decision calculated from the same cursor under a rule row lock.

    The scheduler must lock the rule before reading evidence and incident
    state; the cursor comparison also rejects stale concurrent evaluations.
    """
    row = lock_rule(db, rule_id)
    if row is None or not row.enabled or row.cursor_at != expected_cursor:
        return None
    observed = decision.observed_at
    if observed is None:
        return None
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("Observation timestamp must be timezone-aware")
    if observed < row.evaluate_after or (row.cursor_at is not None and observed <= row.cursor_at):
        return None
    if decision.action not in ("open", "resolve", "hold"):
        raise ValueError("Invalid incident action")
    if decision.value is not None and not isfinite(decision.value):
        raise ValueError("Invalid incident evidence value")
    incident = get_open_incident(db, rule_id)
    changed = None
    if decision.action == "open" and incident is None:
        changed = PortIncident(rule_id=rule_id, status="open",
                               reason=decision.reason, started_at=observed,
                               opened_value=decision.value)
        db.add(changed)
    elif decision.action == "resolve" and incident is not None:
        if observed < incident.started_at:
            raise ValueError("Recovery precedes incident")
        incident.status = "resolved"
        incident.resolved_at = observed
        incident.recovery_reason = decision.reason
        incident.resolved_value = decision.value
        changed = incident
    row.cursor_at = observed
    row.last_outcome = decision.reason
    db.flush()
    return changed
