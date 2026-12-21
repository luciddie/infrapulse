"""Encrypted credential storage with MultiFernet key rotation for Integration SDK."""
import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.config import settings


def _derive_fernet(secret: str) -> Fernet:
    digest = hashlib.sha256(b"infrapulse-integration-creds-v2:" + secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _get_multi_fernet() -> MultiFernet:
    if settings.integration_encryption_key is not None:
        primary_secret = settings.integration_encryption_key.get_secret_value()
    elif settings.api_key is not None:
        primary_secret = settings.api_key.get_secret_value()
    else:
        primary_secret = settings.postgres_password.get_secret_value()

    fernets = [_derive_fernet(primary_secret)]
    if settings.integration_encryption_previous_keys is not None:
        raw_prev = settings.integration_encryption_previous_keys.get_secret_value()
        for item in raw_prev.split(","):
            trimmed = item.strip()
            if trimmed:
                fernets.append(_derive_fernet(trimmed))
    return MultiFernet(fernets)


def encrypt_credentials(credentials: dict | None) -> str | None:
    if not credentials:
        return None
    payload = json.dumps(credentials, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _get_multi_fernet().encrypt(payload).decode("ascii")


def decrypt_credentials(token: str | None) -> dict:
    if not token:
        return {}
    try:
        raw = _get_multi_fernet().decrypt(token.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (InvalidToken, ValueError, TypeError):
        return {}


def rotate_encrypted_credentials(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _get_multi_fernet().rotate(token.encode("ascii")).decode("ascii")
    except InvalidToken:
        return None
