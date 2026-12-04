"""Authenticated archive envelopes; never persist key material."""
import base64
import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from ipaddress import IPv4Address
from types import MappingProxyType
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag

from app.services.routeros.configuration_snapshot import MAX_PAYLOAD

KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,64}", re.ASCII)


class ArchiveCryptoError(ValueError):
    """Sanitized failure, without plaintext or key material."""


@dataclass(frozen=True)
class ArchiveMetadata:
    archive_uid: UUID
    device_uid: UUID
    expected_ip: IPv4Address
    schema_version: int
    started_at: datetime
    finished_at: datetime
    key_id: str

    def associated_data(self) -> bytes:
        if (not isinstance(self.archive_uid, UUID) or not isinstance(self.device_uid, UUID)
                or not isinstance(self.expected_ip, IPv4Address)
                or type(self.schema_version) is not int or not 1 <= self.schema_version <= 65535
                or not isinstance(self.key_id, str) or not KEY_ID.fullmatch(self.key_id)):
            raise ArchiveCryptoError("Invalid archive metadata")
        for value in (self.started_at, self.finished_at):
            if not isinstance(value, datetime) or value.utcoffset() is None:
                raise ArchiveCryptoError("Invalid archive timestamps")
        if self.finished_at < self.started_at:
            raise ArchiveCryptoError("Invalid archive timestamps")
        return json.dumps({
            "envelope_version": 1,
            "archive_uid": str(self.archive_uid),
            "device_uid": str(self.device_uid),
            "expected_ip": str(self.expected_ip),
            "schema_version": self.schema_version,
            "started_at": self.started_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
            "finished_at": self.finished_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
            "key_id": self.key_id,
        }, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


@dataclass(frozen=True)
class ArchiveKeyring:
    active_key_id: str
    _keys: MappingProxyType = field(repr=False)

    def key(self, key_id: str) -> bytes:
        try:
            return self._keys[key_id]
        except (KeyError, TypeError):
            raise ArchiveCryptoError("Archive key unavailable") from None


def load_keyring(raw: str) -> ArchiveKeyring:
    """Strict JSON: active_key_id and keys (standard base64, 32 bytes each)."""
    try:
        if not isinstance(raw, str) or len(raw) > 16384:
            raise ValueError
        data = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(data, dict) or set(data) != {"active_key_id", "keys"}:
            raise ValueError
        active, encoded = data["active_key_id"], data["keys"]
        if not isinstance(active, str) or not isinstance(encoded, dict) or not 1 <= len(encoded) <= 16:
            raise ValueError
        keys = {}
        for key_id, value in encoded.items():
            if not KEY_ID.fullmatch(key_id) or not isinstance(value, str) or len(value) != 44:
                raise ValueError
            key = base64.b64decode(value, validate=True)
            if len(key) != 32 or base64.b64encode(key).decode("ascii") != value:
                raise ValueError
            keys[key_id] = key
        if active not in keys or len(set(keys.values())) != len(keys):
            raise ValueError
        return ArchiveKeyring(active, MappingProxyType(keys))
    except (ValueError, TypeError, RecursionError):
        raise ArchiveCryptoError("Invalid archive keyring") from None


@dataclass(frozen=True)
class EncryptedArchive:
    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)


def encrypt_archive(payload: bytes, metadata: ArchiveMetadata, keyring: ArchiveKeyring) -> EncryptedArchive:
    if type(payload) is not bytes or not 1 <= len(payload) <= MAX_PAYLOAD:
        raise ArchiveCryptoError("Invalid archive payload size")
    if metadata.key_id != keyring.active_key_id:
        raise ArchiveCryptoError("Archive encryption requires active key")
    aad = metadata.associated_data()
    nonce = os.urandom(12)
    # Digest stays inside the authenticated ciphertext, not public metadata.
    plaintext = hashlib.sha256(payload).digest() + payload
    ciphertext = AESGCM(keyring.key(metadata.key_id)).encrypt(nonce, plaintext, aad)
    return EncryptedArchive(nonce, ciphertext)


def decrypt_archive(envelope: EncryptedArchive, metadata: ArchiveMetadata,
                    keyring: ArchiveKeyring) -> bytes:
    if (type(envelope.nonce) is not bytes or len(envelope.nonce) != 12
            or type(envelope.ciphertext) is not bytes
            or not 49 <= len(envelope.ciphertext) <= MAX_PAYLOAD + 48):
        raise ArchiveCryptoError("Invalid archive envelope")
    aad = metadata.associated_data()
    try:
        plaintext = AESGCM(keyring.key(metadata.key_id)).decrypt(
            envelope.nonce, envelope.ciphertext, aad)
    except InvalidTag:
        raise ArchiveCryptoError("Archive authentication failed") from None
    digest, payload = plaintext[:32], plaintext[32:]
    if not hmac.compare_digest(digest, hashlib.sha256(payload).digest()):
        raise ArchiveCryptoError("Archive digest mismatch")
    return payload
