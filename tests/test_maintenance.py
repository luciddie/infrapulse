from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select, func

from app.config import settings
from app.database import SessionLocal
from app.models.device import Device
from app.models.asset import DeviceGroup, DeviceGroupMember
from app.models.maintenance import MaintenanceTarget, MaintenanceSuppression
from app.models.port_alert import PortNotification
from app.models.incident import Incident
from app.models.service_incident import ServiceIncident
from app.repositories.maintenance import create_window, cancel_window, MaintenanceError
from app.services.maintenance_windows import MaintenanceRequest, covers, window_state
from app.services.maintenance_policy import decide
from app.services import health_checker, service_checker, port_notification_outbox as outbox
from app.repositories.services import create_service
from app.repositories.port_alerts import create_rule, apply_decision
from app.services.port_alert_rules import PortAlertRule
from app.services.port_alert_engine import AlertDecision
from app.main import app


@pytest.fixture
def target(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("maintenance-test-key"))
    monkeypatch.setattr(settings, "maintenance_enabled", True)
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.10")
        db.add(device)
        db.flush()
        return device.id, device.device_uid


def request(uid, now, **changes):
    return MaintenanceRequest.model_validate(dict(
        target_type="device", device_uid=uid, ends_at=now+timedelta(hours=1),
        reason="Fixture maintenance") | changes)


@pytest.mark.parametrize("changes", [
    {"ends_at": "2026-12-05T12:00:00"},
    {"ends_at": 1760000000},
    {"reason": "  "},
    {"reason": "bad\nreason"},
    {"group_id": 1},
    {"target_type": "group"},
])
def test_invalid_payload(changes):
    with pytest.raises(ValidationError):
        request(uuid4(), datetime.now(timezone.utc), **changes)


@pytest.mark.parametrize("delta", [timedelta(0), timedelta(days=8)])
def test_invalid_interval(target, delta):
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        with pytest.raises(MaintenanceError, match="invalid_interval"):
            create_window(db, request(target[1], now, ends_at=now+delta), now=now)


def test_boundaries_overlap_cancellation_and_dedup(target):
    uid = target[1]
    now = datetime.now(timezone.utc)
    start = now+timedelta(minutes=1)
    end = now+timedelta(hours=1)
    cancel_at = now+timedelta(minutes=30)
    with SessionLocal.begin() as db:
        w = create_window(db, request(uid, now, starts_at=start), now=now)
        assert window_state(w, now) == "scheduled"
        assert not covers(w, start-timedelta(microseconds=1))
        assert covers(w, start) and not covers(w, end)
        args = dict(device_uid=uid, event_kind="device", event_ref="1", event_at=start)
        first = decide(db, **args, now=start)
        assert first.suppressed and first.window_uid == w.window_uid
        second = create_window(db, request(uid, now, starts_at=start+timedelta(seconds=1)), now=now)
        cancel_window(db, w.window_uid, now=cancel_at)
        assert cancel_window(db, w.window_uid, now=end).cancelled_at == cancel_at
        assert not covers(w, cancel_at)
        assert covers(w, start)
        overlap = decide(db, **(args | {"event_ref":"2", "event_at":cancel_at}), now=cancel_at)
        assert overlap.window_uid == second.window_uid
        assert decide(db, **args, now=end).suppressed
        assert not decide(db, **(args | {"event_ref":"3", "event_at":end}), now=end).suppressed
        assert db.scalar(select(func.count()).select_from(MaintenanceSuppression)) == 2


def test_delivery_time_and_disabled_policy(target, monkeypatch):
    uid = target[1]
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        create_window(db, request(uid, now), now=now)
        args = dict(device_uid=uid, event_kind="service", event_ref="10",
                    event_at=now-timedelta(seconds=1), now=now)
        assert decide(db, **args).matched_at == "delivery"
        monkeypatch.setattr(settings, "maintenance_enabled", False)
        assert not decide(db, **args).suppressed


def test_group_snapshot_and_ip_reuse(target):
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        group = DeviceGroup(name="Switches")
        db.add(group)
        db.flush()
        db.add(DeviceGroupMember(group_id=group.id, device_id=target[0]))
        db.flush()
        w = create_window(db, MaintenanceRequest(target_type="group", group_id=group.id,
                          ends_at=now+timedelta(hours=1), reason="Upgrade"), now=now)
        window_uid = w.window_uid
    with SessionLocal.begin() as db:
        db.delete(db.get(Device, target[0]))
    with SessionLocal.begin() as db:
        new = Device(ip_address="192.0.2.10")
        db.add(new)
        db.flush()
        assert new.device_uid != target[1]
        assert list(db.scalars(select(MaintenanceTarget.device_uid).where(
            MaintenanceTarget.window_uid == window_uid))) == [target[1]]
        assert not decide(db, device_uid=new.device_uid, event_kind="device",
                          event_ref="1", event_at=now, now=now).suppressed


def test_api_create_filter_cancel_and_disabled(target, monkeypatch):
    client = TestClient(app)
    base = "/api/maintenance"
    headers = {"X-API-Key": "maintenance-test-key"}
    assert client.get(base+"/summary").status_code == 401
    payload = request(target[1], datetime.now(timezone.utc)).model_dump(mode="json")
    r = client.post(base+"/windows", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    window = r.json()
    assert window["state"] == "active" and window["effective"]
    assert window["device_uids"] == [str(target[1])]
    assert client.get(base+"/windows", params={"state":"active","device_uid":str(target[1])}, headers=headers).json()["total"] == 1
    assert client.get(base+"/summary", headers=headers).json()["states"]["active"] == 1
    assert client.get(base+"/windows", params={"limit":51}, headers=headers).status_code == 422
    path = base+"/windows/"+window["window_uid"]+"/cancel"
    assert client.post(path, headers=headers).json()["state"] == "cancelled"
    assert client.post(path, headers=headers).status_code == 200
    monkeypatch.setattr(settings, "maintenance_enabled", False)
    assert client.post(base+"/windows", json=payload, headers=headers).status_code == 409
    assert client.get(base+"/windows", headers=headers).json()["total"] == 1
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get(base+"/summary").status_code == 403


def test_monitoring_keeps_incidents_and_suppresses_notifications(target, monkeypatch):
    now = datetime.now(timezone.utc)-timedelta(seconds=5)
    with SessionLocal.begin() as db:
        create_window(db, request(target[1], now), now=now)
        service = create_service(db, target[0], "HTTPS", "tcp", port=443)
        service_id = service.id
    monkeypatch.setattr(settings, "incident_failure_threshold", 1)
    monkeypatch.setattr(settings, "service_incident_failure_threshold", 1)
    calls = []
    monkeypatch.setattr(health_checker, "notify_incident", lambda *a: calls.append(a))
    monkeypatch.setattr(service_checker, "notify_service_incident", lambda **k: calls.append(k))
    monkeypatch.setattr(health_checker, "ping_host", lambda ip: {"status":"no_response"})
    monkeypatch.setattr(service_checker, "check_tcp", lambda *a, **k: {"status":"closed"})
    assert health_checker.check_device(target[0])["incident_event"] == "opened"
    assert service_checker.check_service(service_id)["incident_event"] == "opened"
    monkeypatch.setattr(health_checker, "ping_host", lambda ip: {"status":"online"})
    monkeypatch.setattr(service_checker, "check_tcp", lambda *a, **k: {"status":"open"})
    assert health_checker.check_device(target[0])["incident_event"] == "resolved"
    assert service_checker.check_service(service_id)["incident_event"] == "resolved"
    assert calls == []
    with SessionLocal.begin() as db:
        assert db.scalar(select(Incident)).status == "resolved"
        assert db.scalar(select(ServiceIncident)).status == "resolved"
        assert db.scalar(select(func.count()).select_from(MaintenanceSuppression)) == 4


@pytest.mark.parametrize("window_before_enqueue", [True, False])
def test_port_suppression_before_send(target, monkeypatch, window_before_enqueue):
    for flag in ("port_alerts_enabled","port_alert_notifications_enabled","telegram_enabled"):
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(settings, "telegram_bot_token", SecretStr("fixture-token"))
    monkeypatch.setattr(settings, "telegram_chat_id", "fixture-chat")
    rule = PortAlertRule(device_uid=target[1], collector="snmp", interface_key="1",
                         expected_name="ether1", kind="link_down", enabled=True)
    with SessionLocal.begin() as db:
        row = create_rule(db, rule)
        now = row.evaluate_after+timedelta(seconds=1)
        if window_before_enqueue:
            create_window(db, request(target[1], now), now=now)
        incident = apply_decision(db, row.id, AlertDecision("open","observed_link_down",now),
                                  expected_cursor=None)
        outbox.enqueue(db, rule, incident, now=now)
        if not window_before_enqueue:
            create_window(db, request(target[1], now), now=now)
            delivery = outbox.claim_one(db, now=now)
            assert delivery is not None
            assert not outbox.authorize_delivery(db, delivery, now=now)
        record = db.scalar(select(PortNotification))
        assert record.status == "suppressed" and record.lease_token is None
        assert incident.status == "open"
        assert outbox.claim_one(db, now=now+timedelta(hours=2)) is None
        assert db.scalar(select(func.count()).select_from(MaintenanceSuppression)) == 1
