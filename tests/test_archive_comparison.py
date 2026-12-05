import base64
import json
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app import backup_cli
from app.config import settings
from app.database import SessionLocal
from app.models.device import Device
from app.models.configuration_backup import ConfigurationArchive
from app.repositories.configuration_backups import reserve_attempt, save_archive
from app.services.archive_comparison import compare_archives, validate_pair
from app.services.backup_crypto import ArchiveMetadata, ArchiveCryptoError, load_keyring
from app.services.configuration_diff import ConfigurationDiffError
from app.services.routeros.configuration_snapshot import canonical_snapshot, RESOURCE_NAMES


def payload(disabled):
    resources = {name: [] for name in RESOURCE_NAMES}
    resources["config_interfaces"] = [{"name": "private-interface", "type": "ether",
                                      "disabled": disabled, "dynamic": False}]
    return canonical_snapshot(resources)


@pytest.fixture
def pair(monkeypatch):
    raw = json.dumps({"active_key_id": "test", "keys": {
        "test": base64.b64encode(b"a" * 32).decode()}})
    monkeypatch.setattr(settings, "backup_keyring_json", SecretStr(raw))
    keys = load_keyring(raw)
    now = datetime.now(timezone.utc) - timedelta(hours=4)
    ids = []
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.10")
        db.add(device)
        db.flush()
        for i in range(2):
            stamp = now + timedelta(hours=2*i)
            attempt = reserve_attempt(db, device_id=device.id, device_uid=device.device_uid,
                                      expected_ip=device.ip_address, now=stamp)
            metadata = ArchiveMetadata(uuid4(), device.device_uid, IPv4Address(device.ip_address),
                1, stamp, stamp + timedelta(seconds=1), "test")
            ids.append(save_archive(db, attempt_id=attempt, device_id=device.id,
                metadata=metadata, payload=payload(bool(i)), keyring=keys))
    return ids[0], ids[1], keys


def test_compare_archives_and_cli_summary(pair, capsys):
    old, new, keys = pair
    with SessionLocal() as db:
        result = compare_archives(db, old, new, keys)
        assert result.totals == {"added": 0, "removed": 0, "modified": 1}
        assert result.details is None
    assert backup_cli.main(["compare", str(old), str(new)]) == 0
    output = capsys.readouterr().out
    assert json.loads(output)["status"] == "changed"
    assert "private-interface" not in output


def test_reversed_duplicate_and_missing_archives(pair):
    old, new, keys = pair
    with SessionLocal() as db:
        for left, right in ((new, old), (old, old), (old, uuid4())):
            with pytest.raises(ConfigurationDiffError):
                compare_archives(db, left, right, keys)


def test_authenticated_ciphertext_required(pair):
    old, new, keys = pair
    with SessionLocal.begin() as db:
        row = db.get(ConfigurationArchive, new)
        row.ciphertext = bytes([row.ciphertext[0] ^ 1]) + row.ciphertext[1:]
    with SessionLocal() as db:
        with pytest.raises(ArchiveCryptoError):
            compare_archives(db, old, new, keys)


def test_incompatible_metadata():
    now = datetime.now(timezone.utc)
    old = ArchiveMetadata(uuid4(), uuid4(), IPv4Address("192.0.2.1"),
        1, now, now + timedelta(seconds=1), "test")
    new = replace(old, archive_uid=uuid4(), started_at=now+timedelta(seconds=2),
                  finished_at=now+timedelta(seconds=3))
    validate_pair(old, new)
    for altered in (replace(new, device_uid=uuid4()),
                    replace(new, expected_ip=IPv4Address("192.0.2.2")),
                    replace(new, schema_version=2),
                    replace(new, started_at=now),
                    replace(old, archive_uid=uuid4())):
        with pytest.raises(ConfigurationDiffError):
            validate_pair(old, altered)


@pytest.mark.skipif(os.name != "posix", reason="POSIX export permissions")
def test_detail_export_is_private(pair, tmp_path, capsys):
    old, new, _ = pair
    tmp_path.chmod(0o700)
    path = tmp_path / "diff.json"
    args = ["compare", str(old), str(new), "--output", str(path), "--allow-plaintext"]
    assert backup_cli.main(args) == 0
    assert "private-interface" not in capsys.readouterr().out
    report = json.loads(path.read_bytes())
    change = report["changes"]["config_interfaces"]["modified"][0]
    assert change["before"]["disabled"] is False
    assert change["after"]["disabled"] is True
    assert path.stat().st_mode & 0o777 == 0o600
    assert backup_cli.main(args) == 1


def test_explicit_export_consent(pair):
    old, new, _ = pair
    for flags in (["--output", "diff.json"], ["--allow-plaintext"]):
        with pytest.raises(SystemExit) as exc:
            backup_cli.main(["compare", str(old), str(new), *flags])
        assert exc.value.code == 2


def test_automatic_drift_baseline_and_changed(pair):
    from app.models.configuration_diff import ConfigurationDiffRecord
    from app.services.configuration_drift import evaluate_one
    old, new, keys = pair
    with SessionLocal.begin() as db:
        assert evaluate_one(db, old, keys) == "baseline"
        assert evaluate_one(db, new, keys) == "changed"
        assert evaluate_one(db, new, keys) is None
        row = db.get(ConfigurationDiffRecord, new)
        assert row.previous_archive_uid == old
        assert row.config_interfaces_modified == 1
        assert row.error_code is None


def test_drift_scheduler_catches_up_after_restart(pair):
    from types import SimpleNamespace
    from app.services.configuration_drift import DriftScheduler
    old, new, keys = pair
    with SessionLocal() as db:
        uid = db.get(ConfigurationArchive, old).device_uid
    targets = [(SimpleNamespace(device_uid=uid), None)]
    now = [0]
    scheduler = DriftScheduler(targets, keys, clock=lambda: now[0])
    assert scheduler.run_due(can_dispatch=lambda: False) is None
    assert scheduler.run_due() == "baseline"
    assert scheduler.run_due() is None
    restarted = DriftScheduler(targets, keys, clock=lambda: now[0])
    assert restarted.run_due() == "changed"
    now[0] = 60
    assert restarted.run_due() is None


def test_drift_corrupt_archive_never_unchanged(pair):
    from app.models.configuration_diff import ConfigurationDiffRecord
    from app.services.configuration_drift import evaluate_one
    old, new, keys = pair
    with SessionLocal.begin() as db:
        row = db.get(ConfigurationArchive, new)
        row.ciphertext = bytes([row.ciphertext[0] ^ 1]) + row.ciphertext[1:]
    with SessionLocal.begin() as db:
        assert evaluate_one(db, new, keys) == "error"
        row = db.get(ConfigurationDiffRecord, new)
        assert row.error_code == "invalid_archive"
        assert row.config_interfaces_modified == 0


def test_drift_missing_key_and_leadership_loss(pair):
    from app.models.configuration_diff import ConfigurationDiffRecord
    from app.services.configuration_drift import evaluate_one
    old, new, keys = pair
    missing = load_keyring(json.dumps({"active_key_id": "other", "keys": {
        "other": base64.b64encode(b"b" * 32).decode()}}))
    with SessionLocal.begin() as db:
        probes = iter([True, False])
        assert evaluate_one(db, old, keys, can_dispatch=lambda: next(probes)) is None
        assert db.get(ConfigurationDiffRecord, old) is None
        assert evaluate_one(db, old, missing) == "error"
        assert db.get(ConfigurationDiffRecord, old).error_code == "key_unavailable"


def test_diff_api_metadata_only(pair, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services.configuration_drift import evaluate_one
    old, new, keys = pair
    with SessionLocal.begin() as db:
        assert evaluate_one(db, old, keys) == "baseline"
        assert evaluate_one(db, new, keys) == "changed"
    client = TestClient(app)
    prefix = "/api/configuration-diffs"
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get(prefix).status_code == 403
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("fixture-key"))
    assert client.get(prefix).status_code == 401
    headers = {"X-API-Key": "fixture-key"}
    response = client.get(prefix+"?status=changed", headers=headers)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    row = response.json()["comparisons"][0]
    assert set(row) == {"current_archive_uid", "previous_archive_uid", "device_uid",
                        "evaluated_at", "status", "error_code", "counts", "totals"}
    assert row["totals"]["modified"] == 1
    assert "private-interface" not in response.text
    assert client.get(prefix+"/"+str(old), headers=headers).json()["totals"] is None
    assert client.get(prefix+"/"+str(new), headers=headers).json() == row
    assert client.get(prefix+"/summary", headers=headers).json()["statuses"]["changed"] == 1
    assert client.get(prefix+"?device_uid="+str(uuid4()), headers=headers).json()["total"] == 0
    assert client.get(prefix+"?limit=201", headers=headers).status_code == 422
    assert client.get(prefix+"/"+str(uuid4()), headers=headers).status_code == 404
    assert client.post(prefix, headers=headers).status_code == 405


@pytest.fixture
def notifications_enabled(monkeypatch):
    monkeypatch.setattr(settings, "configuration_drift_enabled", True)
    monkeypatch.setattr(settings, "configuration_drift_notifications_enabled", True)
    monkeypatch.setattr(settings, "telegram_enabled", True)
    monkeypatch.setattr(settings, "telegram_bot_token", SecretStr("fixture"))
    monkeypatch.setattr(settings, "telegram_chat_id", "fixture")


def test_drift_notification_no_historical_replay(pair, notifications_enabled):
    from app.models.configuration_diff import ConfigurationDriftNotification as Notification
    from app.services.configuration_drift import evaluate_one
    old, new, keys = pair
    with SessionLocal.begin() as db:
        assert evaluate_one(db, new, keys, notifications_since=datetime.now(timezone.utc)) == "changed"
        assert db.get(Notification, new) is None


def test_drift_notification_dedup_retry_and_redaction(pair, notifications_enabled):
    from app.models.configuration_diff import ConfigurationDriftNotification as Notification
    from app.services.configuration_drift import evaluate_one
    from app.services.drift_notification_outbox import enqueue, claim_one, acknowledge
    old, new, keys = pair
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        assert evaluate_one(db, new, keys) == "changed"
        values = {"current_archive_uid": new, "status": "changed"}
        for _ in range(2):
            enqueue(db, values, captured_at=now, now=now, enabled_since=now-timedelta(seconds=1))
        first = claim_one(db, now=now)
        assert first is not None
        assert "Modified: 1" in first.message
        assert "private-interface" not in first.message
        assert "192.0.2.10" not in first.message and str(new) not in first.message
        assert claim_one(db, now=now) is None
        assert acknowledge(db, first, success=False, now=now)
    with SessionLocal.begin() as db:
        assert claim_one(db, now=now+timedelta(seconds=29)) is None
        second = claim_one(db, now=now+timedelta(seconds=30))
        assert second.token != first.token
        assert not acknowledge(db, first, success=True, now=now)
        assert acknowledge(db, second, success=True, now=now+timedelta(seconds=30))
        db.flush()
        assert db.get(Notification, new).status == "sent"


def test_notification_expiry_and_disabled_delivery(pair, notifications_enabled, monkeypatch):
    from app.models.configuration_diff import ConfigurationDriftNotification as Notification
    from app.services.configuration_drift import evaluate_one
    from app.services.drift_notification_outbox import enqueue, claim_one, deliver_pending
    old, new, keys = pair
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        evaluate_one(db, new, keys)
        enqueue(db, {"current_archive_uid": new, "status": "changed"},
                captured_at=now, now=now, enabled_since=now)
    monkeypatch.setattr(settings, "configuration_drift_notifications_enabled", False)
    assert deliver_pending(sender=lambda message: pytest.fail("unexpected send")) == 0
    with SessionLocal.begin() as db:
        assert claim_one(db, now=now+timedelta(hours=1)) is None
        assert db.get(Notification, new).status == "expired"


@pytest.mark.parametrize("before_enqueue", [True, False])
def test_drift_maintenance_suppression(pair, notifications_enabled, monkeypatch, before_enqueue):
    from app.models.configuration_diff import ConfigurationDriftNotification as Notification
    from app.models.maintenance import MaintenanceSuppression
    from app.repositories.maintenance import create_window
    from app.services.maintenance_windows import MaintenanceRequest
    from app.services.configuration_drift import evaluate_one
    from app.services import drift_notification_outbox as outbox
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "maintenance_enabled", True)
    old, new, keys = pair
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        assert evaluate_one(db, new, keys) == "changed"
        archive = db.get(ConfigurationArchive, new)
        start = archive.finished_at if before_enqueue else now
        def window():
            return create_window(db, MaintenanceRequest(target_type="device",
                device_uid=archive.device_uid, ends_at=start+timedelta(hours=1),
                reason="Test maintenance"), now=start)
        if before_enqueue:
            window()
        outbox.enqueue(db, {"current_archive_uid":new,"status":"changed"},
                       captured_at=now, now=now, enabled_since=now)
        if not before_enqueue:
            window()
            delivery = outbox.claim_one(db, now=now)
            assert delivery is not None
            assert not outbox.authorize_delivery(db, delivery, now=now)
        row = db.get(Notification, new)
        assert row.status == "suppressed" and row.lease_token is None
        audit = db.scalar(select(MaintenanceSuppression))
        assert audit.event_at == archive.finished_at
        assert audit.matched_at == ("event" if before_enqueue else "delivery")
        assert outbox.claim_one(db, now=now+timedelta(hours=2)) is None
