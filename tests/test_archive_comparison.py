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
