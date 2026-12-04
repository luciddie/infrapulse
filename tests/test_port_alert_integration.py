from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
import pytest

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.topology import NetworkInterface
from app.models.port_alert import PortIncident, PortNotification
from app.repositories.interface_samples import record_interface_sample
from app.repositories.port_alerts import create_rule
from app.services.port_alert_rules import PortAlertRule
from app.services.port_alert_evaluator import evaluate_rule


def seed():
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.10", device_uid=uuid4())
        db.add(device)
        db.flush()
        port = NetworkInterface(device_id=device.id, collector="snmp",
                                interface_key="1", name="ether1",
                                admin_status="up", oper_status="up")
        db.add(port)
        db.flush()
        rule = create_rule(db, PortAlertRule(device_uid=device.device_uid,
                           collector="snmp", interface_key="1", expected_name="ether1",
                           kind="link_down", enabled=True))
        return rule.id, port.id, rule.evaluate_after


def samples(port_id, start, states, offset=0):
    with SessionLocal.begin() as db:
        for i, status in enumerate(states, offset):
            record_interface_sample(db, interface_id=port_id,
                collected_at=start+timedelta(seconds=i*60),
                interface_name="ether1", mac_address=None,
                admin_status="up", oper_status=status)


def run(rule_id, now):
    with SessionLocal.begin() as db:
        return evaluate_rule(db, rule_id, now=now)


def test_open_deduplicate_recover_and_api(monkeypatch):
    for flag in ("port_alerts_enabled", "port_alert_notifications_enabled", "telegram_enabled"):
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(settings, "telegram_bot_token", SecretStr("fixture-token"))
    monkeypatch.setattr(settings, "telegram_chat_id", "fixture-chat")
    rule, port, start = seed()
    samples(port, start, ["up", "down", "down"])
    now = start+timedelta(seconds=121)
    opened = run(rule, now)
    assert opened.status == "open"
    assert run(rule, now) is None
    samples(port, start, ["up", "up"], offset=3)
    resolved = run(rule, start+timedelta(seconds=241))
    assert resolved.id == opened.id and resolved.status == "resolved"
    with SessionLocal() as db:
        assert len(list(db.scalars(select(PortIncident)))) == 1
        assert len(list(db.scalars(select(PortNotification)))) == 2
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("fixture-key"))
    client = TestClient(app)
    assert client.get("/api/port-incidents").status_code == 401
    headers = {"X-API-Key": "fixture-key"}
    response = client.get("/api/port-incidents?status=resolved&kind=link_down", headers=headers)
    assert response.status_code == 200
    result = response.json()
    assert result["total"] == 1
    assert result["incidents"][0]["id"] == str(opened.id)
    assert set(result["incidents"][0]["notifications"]) == {"open", "resolved"}
    assert "fixture-token" not in response.text and "lease_token" not in response.text
    assert client.get("/api/port-incidents?status=open", headers=headers).json()["total"] == 0
    assert client.get("/api/port-incidents/summary", headers=headers).json()["resolved_incidents"] == 1
    assert client.get("/api/port-alert-rules", headers=headers).json()["total"] == 1
    assert client.get("/api/port-incidents/999999", headers=headers).status_code == 404


def test_stale_and_changed_identity():
    rule, port, start = seed()
    samples(port, start, ["up", "down", "down"])
    assert run(rule, start+timedelta(hours=1)) is None
    with SessionLocal.begin() as db:
        db.get(NetworkInterface, port).name = "replacement"
    assert run(rule, start+timedelta(seconds=121)) is None
    with SessionLocal() as db:
        assert db.scalar(select(PortIncident)) is None


def test_database_rejects_duplicate_open_incident():
    rule, port, start = seed()
    samples(port, start, ["up", "down", "down"])
    run(rule, start+timedelta(seconds=121))
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as db:
            db.add(PortIncident(rule_id=rule, status="open", reason="duplicate",
                                started_at=start))
            db.flush()
