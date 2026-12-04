from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.port_alert import PortNotification
from app.repositories.port_alerts import create_rule, apply_decision
from app.services.port_alert_rules import PortAlertRule
from app.services.port_alert_engine import AlertDecision
from app.services.port_notification_outbox import enqueue, claim_one, acknowledge, deliver_pending


def enable(monkeypatch):
    for name in ("port_alerts_enabled", "port_alert_notifications_enabled", "telegram_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(settings, "telegram_bot_token", SecretStr("fixture-token"))
    monkeypatch.setattr(settings, "telegram_chat_id", "fixture-chat")


def seed(monkeypatch):
    enable(monkeypatch)
    rule = PortAlertRule(device_uid=uuid4(), collector="snmp", interface_key="1",
                         expected_name="ether1", kind="link_down", enabled=True)
    with SessionLocal.begin() as db:
        row = create_rule(db, rule)
        now = row.evaluate_after + timedelta(seconds=1)
        incident = apply_decision(db, row.id, AlertDecision("open", "observed_link_down", now),
                                  expected_cursor=None)
        enqueue(db, rule, incident, now=now)
        enqueue(db, rule, incident, now=now)
    return now


def test_outbox_deduplicates_and_retries(monkeypatch):
    now = seed(monkeypatch)
    with SessionLocal.begin() as db:
        assert len(list(db.scalars(select(PortNotification)))) == 1
        delivery = claim_one(db, now=now)
        assert delivery is not None
    with SessionLocal.begin() as db:
        assert claim_one(db, now=now) is None
        assert acknowledge(db, delivery, success=False, now=now)
    with SessionLocal.begin() as db:
        assert claim_one(db, now=now+timedelta(seconds=29)) is None
        retry = claim_one(db, now=now+timedelta(seconds=30))
        assert retry is not None
        assert not acknowledge(db, delivery, success=True, now=now)
        assert acknowledge(db, retry, success=True, now=now+timedelta(seconds=30))
        row = db.get(PortNotification, retry.id)
        assert row.status == "sent"
        assert row.attempts == 2
        assert "fixture-token" not in row.message


def test_expired_lease_can_be_reclaimed(monkeypatch):
    now = seed(monkeypatch)
    with SessionLocal.begin() as db:
        first = claim_one(db, now=now)
    with SessionLocal.begin() as db:
        second = claim_one(db, now=now+timedelta(seconds=121))
        assert second.id == first.id and second.token != first.token
        assert not acknowledge(db, first, success=True, now=now)
        assert acknowledge(db, second, success=True, now=now+timedelta(seconds=121))


def test_disabled_delivery_does_not_send(monkeypatch):
    seed(monkeypatch)
    monkeypatch.setattr(settings, "port_alert_notifications_enabled", False)
    assert deliver_pending(sender=lambda _: (_ for _ in ()).throw(AssertionError("unexpected send"))) == 0
    with SessionLocal.begin() as db:
        assert db.scalar(select(PortNotification)).attempts == 0


def test_expired_notification_not_sent(monkeypatch):
    now = seed(monkeypatch)
    with SessionLocal.begin() as db:
        assert claim_one(db, now=now+timedelta(hours=1)) is None
        assert db.scalar(select(PortNotification)).status == "expired"
