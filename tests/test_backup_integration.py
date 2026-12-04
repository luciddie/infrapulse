import base64
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.device import Device
from app.models.configuration_backup import ConfigurationArchive, ConfigurationBackupAttempt
from app.repositories.configuration_backups import reserve_attempt, archive_metadata, archive_envelope
from app.services.backup_crypto import load_keyring, decrypt_archive
from app.services.backup_profiles import BackupProfile, load_backup_profiles, resolve_backup_profiles
from app.services.backup_scheduler import run_backup, BackupScheduler
from app.services.routeros.configuration_snapshot import ConfigurationSnapshot
from app.services.routeros.client import RouterOsFailure

REF = "INFRAPULSE_BACKUP_SECRET_LAB"
PAYLOAD = b'{"fixture":"private configuration"}'


@pytest.fixture
def target(monkeypatch):
    monkeypatch.setattr(settings, "network_policy_enabled", False)
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.10")
        db.add(device)
        db.flush()
        profile = BackupProfile(device_uid=device.device_uid, expected_ip=device.ip_address,
                                secret_ref=REF, interval_seconds=3600)
    config = SimpleNamespace(authorize_target=lambda ip: ip)
    keyring = load_keyring(json.dumps({"active_key_id":"test", "keys":{
        "test":base64.b64encode(b"a"*32).decode()}}))
    return profile, config, keyring


async def capture(config, ip):
    now = datetime.now(timezone.utc)
    return ConfigurationSnapshot(now, now, PAYLOAD)


def test_success_durable_due_and_metadata_api(target, monkeypatch):
    assert run_backup(*target, capture=capture) == "success"
    assert run_backup(*target, capture=capture) == "not_due"
    with SessionLocal() as db:
        row = db.scalar(select(ConfigurationArchive))
        archive_uid = row.archive_uid
        assert decrypt_archive(archive_envelope(row), archive_metadata(row), target[2]) == PAYLOAD
        assert PAYLOAD not in row.ciphertext
        assert db.scalar(select(ConfigurationBackupAttempt)).outcome == "success"
    client = TestClient(app)
    prefix = "/api/configuration-backups"
    monkeypatch.setattr(settings, "api_auth_enabled", False)
    assert client.get(prefix+"/archives").status_code == 403
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", SecretStr("fixture-key"))
    assert client.get(prefix+"/summary").status_code == 401
    headers = {"X-API-Key":"fixture-key"}
    response = client.get(prefix+"/archives", headers=headers)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    row = response.json()["archives"][0]
    assert set(row) == {"archive_uid","attempt_id","device_uid","expected_ip","schema_version","started_at","finished_at","payload_size"}
    assert row["archive_uid"] == str(archive_uid)
    assert client.get(prefix+"/archives/"+str(archive_uid), headers=headers).json() == row
    assert client.get(prefix+"/archives/"+str(uuid4()), headers=headers).status_code == 404
    assert client.get(prefix+"/archives?device_uid="+str(uuid4()), headers=headers).json()["total"] == 0
    assert client.get(prefix+"/attempts?outcome=error", headers=headers).json()["total"] == 0
    summary = client.get(prefix+"/summary", headers=headers).json()
    assert summary["total_archives"] == 1 and summary["payload_bytes"] == len(PAYLOAD)
    assert client.get(prefix+"/archives?limit=201", headers=headers).status_code == 422
    assert client.post(prefix+"/archives", headers=headers).status_code == 405


def test_failed_capture_does_not_create_archive(target):
    async def fail(*args):
        raise RouterOsFailure("timeout")
    assert run_backup(*target, capture=fail) == "timeout"
    with SessionLocal() as db:
        assert db.scalar(select(ConfigurationArchive)) is None
        row = db.scalar(select(ConfigurationBackupAttempt))
        assert row.outcome == "error" and row.error_code == "timeout"
    assert run_backup(*target, capture=capture) == "not_due"


def test_changed_identity_during_capture(target):
    async def changed(*args):
        with SessionLocal.begin() as db:
            device = db.scalar(select(Device))
            device.ip_address = "192.0.2.11"
        return await capture(*args)
    assert run_backup(*target, capture=changed) == "identity_changed"
    with SessionLocal() as db:
        assert db.scalar(select(ConfigurationArchive)) is None
        assert db.scalar(select(ConfigurationBackupAttempt)).error_code == "identity_changed"


def test_interrupted_capture(target):
    permitted = [True]
    async def interrupted(*args):
        permitted[0] = False
        return await capture(*args)
    assert run_backup(*target, capture=interrupted, can_dispatch=lambda:permitted[0]) == "interrupted"
    with SessionLocal() as db:
        assert db.scalar(select(ConfigurationArchive)) is None
        assert db.scalar(select(ConfigurationBackupAttempt)).error_code == "interrupted"


def test_abandoned_attempt_recovery(target):
    profile = target[0]
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        device = db.scalar(select(Device))
        args = dict(device_id=device.id, device_uid=profile.device_uid, expected_ip=profile.expected_ip)
        first = reserve_attempt(db, **args, now=now-timedelta(hours=2))
    with SessionLocal.begin() as db:
        second = reserve_attempt(db, **args, now=now)
        assert second and second != first
        assert db.get(ConfigurationBackupAttempt, first).error_code == "interrupted"


def test_disabled_and_round_robin(target):
    assert resolve_backup_profiles(load_backup_profiles('{"enabled":false}'), None, environ={}) == ((), None)
    now = [0]
    calls = []
    scheduler = BackupScheduler([(1, None), (2, None)], None, clock=lambda:now[0],
        runner=lambda profile, config, keys, **kw: calls.append(profile))
    scheduler.run_due()
    scheduler.run_due()
    now[0] = 60
    scheduler.run_due(can_dispatch=lambda:False)
    scheduler.run_due()
    assert calls == [1,2]
    with pytest.raises(ValueError):
        load_backup_profiles('{"enabled":true,"targets":[]}')
