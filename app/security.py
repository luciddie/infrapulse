"""Application-level access controls for the trusted operator lab."""
import hmac
import logging
from ipaddress import IPv4Network

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app.config import settings

logger = logging.getLogger("infrapulse.security")
key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(key: str | None = Security(key_header)) -> None:
    if not settings.api_auth_enabled:
        return
    expected = settings.api_key.get_secret_value() if settings.api_key else ""
    if not expected or not key or not hmac.compare_digest(key.encode("utf-8"), expected.encode("utf-8")):
        logger.warning("event=api_auth_denied")
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


class NetworkPolicyError(ValueError):
    """Network target is outside the configured operator scope."""


def enforce_network_policy(target: str) -> None:
    if not settings.network_policy_enabled:
        return
    try:
        candidate = IPv4Network(target, strict=False)
        allowed = [IPv4Network(item.strip(), strict=True) for item in settings.allowed_networks.split(",") if item.strip()]
        permitted = any(candidate.subnet_of(network) for network in allowed)
    except ValueError:
        permitted = False
    if not permitted:
        logger.warning("event=network_policy_denied")
        raise NetworkPolicyError("Target outside allowed networks")
