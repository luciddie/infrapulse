import os
import json
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
from uuid import uuid4
import base64

import pytest

from app import backup_cli
from app.database import SessionLocal
from app.models.device import Device
from app.repositories.configuration_backups import reserve_attempt, save_archive
from app.services.backup_crypto import ArchiveMetadata, load_keyring
from app.config import settings
from pydantic import SecretStr


def seed(monkeypatch):
    raw = json.dumps({"active_key_id": "test", "keys": {
        "test": base64.b64encode(b"a" * 32).decode()}})
    monkeypatch.setattr(settings, "backup_keyring_json", SecretStr(raw))
    now = datetime.now(timezone.utc)
    payload = b'{"fixture":"private configuration"}'
    with SessionLocal.begin() as db:
        device = Device(ip_address="192.0.2.1")
        db.add(device)
        db.flush()
        attempt = reserve_attempt(db, device_id=device.id, device_uid=device.device_uid,
                                  expected_ip=device.ip_address, now=now)
        metadata = ArchiveMetadata(uuid4(), device.device_uid, IPv4Address(device.ip_address),
                                   1, now, now+timedelta(seconds=1), "test")
        archive = save_archive(db, attempt_id=attempt, device_id=device.id,
                               metadata=metadata, payload=payload, keyring=load_keyring(raw))
    return archive, payload


def test_metadata_list_and_verify(monkeypatch, capsys):
    archive, payload = seed(monkeypatch)
    assert backup_cli.main(["list"]) == 0
    result = capsys.readouterr().out
    assert json.loads(result)[0]["archive_uid"] == str(archive)
    assert "private configuration" not in result and "ciphertext" not in result
    assert backup_cli.main(["attempts"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["outcome"] == "success"
    assert backup_cli.main(["verify", str(archive)]) == 0
    assert "verification successful" in capsys.readouterr().out
    monkeypatch.setattr(settings, "backup_keyring_json", None)
    assert backup_cli.main(["verify", str(archive)]) == 1
    assert "private configuration" not in capsys.readouterr().err


@pytest.mark.skipif(os.name != "posix", reason="POSIX export permissions")
def test_export_private_no_overwrite(monkeypatch, tmp_path, capsys):
    archive, payload = seed(monkeypatch)
    tmp_path.chmod(0o700)
    output = tmp_path / "snapshot.json"
    args = ["export", str(archive), "--output", str(output), "--allow-plaintext"]
    assert backup_cli.main(args) == 0
    assert output.read_bytes() == payload
    assert output.stat().st_mode & 0o777 == 0o600
    assert "private configuration" not in capsys.readouterr().out
    assert backup_cli.main(args) == 1
    assert output.read_bytes() == payload


@pytest.mark.skipif(os.name != "posix", reason="POSIX export permissions")
def test_export_rejects_public_directory_and_symlink(tmp_path):
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        backup_cli.export_private(tmp_path / "snapshot.json", b"fixture")
    tmp_path.chmod(0o700)
    target = tmp_path / "target"
    target.write_bytes(b"untouched")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(OSError):
        backup_cli.export_private(link, b"fixture")
    assert target.read_bytes() == b"untouched"


def test_export_requires_explicit_plaintext_consent():
    with pytest.raises(SystemExit) as exc:
        backup_cli.parser().parse_args(["export", str(uuid4()), "--output", "snapshot.json"])
    assert exc.value.code == 2
