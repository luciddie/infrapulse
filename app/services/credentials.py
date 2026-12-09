"""Encrypted credential storage for Integration SDK connections."""
import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def _get_fernet() -> Fernet:
    if settings.integration_encryption_key is not None:
        raw_secret = settings.integration_encryption_key.get_secret_value().encode("utf-8")
    elif settings.api_key is not None:
        raw_secret = settings.api_key.get_secret_value().encode("utf-8")
    else:
        raw_secret = settings.postgres_password.get_secret_value().encode("utf-8")
    digest = hashlib.sha256(b"infrapulse-integration-creds-v2:" + raw_secret).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_credentials(credentials: dict | None) -> str | None:
    if not credentials:
        return None
    payload = json.dumps(credentials, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _get_fernet().encrypt(payload).decode("ascii")


def decrypt_credentials(token: str | None) -> dict:
    if not token:
        return {}
    try:
        raw = _get_fernet().decrypt(token.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (InvalidToken, ValueError, TypeError):
        return {}
