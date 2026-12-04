import base64
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
from uuid import uuid4

import pytest

from app.services.backup_crypto import (
    ArchiveCryptoError, ArchiveMetadata, load_keyring, encrypt_archive, decrypt_archive,
)


def ring(active="old", include_old=True):
    keys = {"new": base64.b64encode(b"n" * 32).decode()}
    if include_old:
        keys["old"] = base64.b64encode(b"o" * 32).decode()
    return load_keyring(json.dumps({"active_key_id": active, "keys": keys}))


def metadata():
    now = datetime.now(timezone.utc)
    return ArchiveMetadata(uuid4(), uuid4(), IPv4Address("192.0.2.1"), 1,
                           now, now + timedelta(seconds=1), "old")


def test_round_trip_random_nonce_and_hidden_repr():
    m = metadata()
    keys = ring()
    payload = b'{"fixture":"confidential"}'
    a = encrypt_archive(payload, m, keys)
    b = encrypt_archive(payload, m, keys)
    assert a.nonce != b.nonce and a.ciphertext != b.ciphertext
    assert decrypt_archive(a, m, keys) == payload
    assert "confidential" not in repr(a)
    assert "oooooooo" not in repr(keys)


@pytest.mark.parametrize("field,value", [
    ("archive_uid", uuid4()), ("device_uid", uuid4()),
    ("expected_ip", IPv4Address("192.0.2.2")), ("schema_version", 2),
    ("key_id", "new"),
])
def test_metadata_tampering(field, value):
    m = metadata()
    keys = ring()
    archive = encrypt_archive(b"fixture", m, keys)
    with pytest.raises(ArchiveCryptoError, match="authentication"):
        decrypt_archive(archive, replace(m, **{field: value}), keys)


def test_timestamps_are_authenticated_and_timezone_normalized():
    m = metadata()
    keys = ring()
    archive = encrypt_archive(b"fixture", m, keys)
    other = timezone(timedelta(hours=3))
    assert decrypt_archive(archive, replace(m, started_at=m.started_at.astimezone(other)), keys) == b"fixture"
    with pytest.raises(ArchiveCryptoError):
        decrypt_archive(archive, replace(m, finished_at=m.finished_at+timedelta(seconds=1)), keys)


@pytest.mark.parametrize("field", ["nonce", "ciphertext"])
def test_envelope_tampering(field):
    m = metadata()
    keys = ring()
    archive = encrypt_archive(b"fixture", m, keys)
    value = getattr(archive, field)
    with pytest.raises(ArchiveCryptoError):
        decrypt_archive(replace(archive, **{field: bytes([value[0] ^ 1])+value[1:]}), m, keys)


def test_rotation_keeps_old_archive_readable():
    m = metadata()
    old = encrypt_archive(b"fixture", m, ring())
    rotated = ring("new")
    assert decrypt_archive(old, m, rotated) == b"fixture"
    with pytest.raises(ArchiveCryptoError, match="active key"):
        encrypt_archive(b"fixture", m, rotated)
    new_meta = replace(m, key_id="new")
    assert decrypt_archive(encrypt_archive(b"new", new_meta, rotated), new_meta, rotated) == b"new"
    with pytest.raises(ArchiveCryptoError, match="unavailable"):
        decrypt_archive(old, m, ring("new", include_old=False))


@pytest.mark.parametrize("raw", [
    "{}", '{"active_key_id":"x","keys":{"x":"invalid"}}',
    '{"active_key_id":"x","active_key_id":"y","keys":{}}',
    '{"active_key_id":"x","keys":[]}',
])
def test_invalid_keyring(raw):
    with pytest.raises(ArchiveCryptoError, match="Invalid archive keyring"):
        load_keyring(raw)


def test_duplicate_key_material_rejected():
    value = base64.b64encode(b"a"*32).decode()
    with pytest.raises(ArchiveCryptoError):
        load_keyring(json.dumps({"active_key_id":"a","keys":{"a":value,"b":value}}))


def test_size_and_timestamp_limits():
    m = metadata()
    for payload in (b"", b"x"*(2*1024*1024+1)):
        with pytest.raises(ArchiveCryptoError):
            encrypt_archive(payload, m, ring())
    with pytest.raises(ArchiveCryptoError):
        encrypt_archive(b"x", replace(m, started_at=m.started_at.replace(tzinfo=None)), ring())
