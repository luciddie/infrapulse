"""Application-level access controls for the trusted operator lab."""
from collections import deque
import hmac
import logging
import math
import threading
import time
from ipaddress import IPv4Network

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db

logger = logging.getLogger("infrapulse.security")
key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
_SAFE_HTTP_METHODS = {"GET", "HEAD", "OPTIONS"}


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter per client key."""

    def __init__(self, max_buckets: int = 2048) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._max_buckets = max_buckets

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    def check(self, client_key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._buckets.get(client_key)
            if bucket is None:
                if len(self._buckets) >= self._max_buckets:
                    stale = [
                        k for k, q in self._buckets.items()
                        if not q or q[-1] <= cutoff
                    ]
                    for k in stale:
                        del self._buckets[k]
                    if len(self._buckets) >= self._max_buckets:
                        oldest_key = next(iter(self._buckets))
                        del self._buckets[oldest_key]
                bucket = deque()
                self._buckets[client_key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, math.ceil(bucket[0] + window_seconds - now))
                return False, retry_after

            bucket.append(now)
            return True, 0


rate_limiter = RateLimiter()
login_rate_limiter = RateLimiter()


def is_valid_api_key(key: str | None) -> bool:
    expected = settings.api_key.get_secret_value() if settings.api_key else ""
    return bool(
        expected
        and key
        and hmac.compare_digest(key.encode("utf-8"), expected.encode("utf-8"))
    )


def require_api_key(
    request: Request,
    key: str | None = Security(key_header),
    db: Session = Depends(get_db),
) -> None:
    if not settings.api_auth_enabled:
        return
    if is_valid_api_key(key):
        request.state.auth_user = {"username": "api-key", "role": "admin"}
        return

    from app.services.auth import resolve_session_from_token, verify_csrf

    raw_session_token = request.cookies.get(settings.session_cookie_name)
    resolved = resolve_session_from_token(db, raw_session_token)
    if resolved is not None:
        _user, session = resolved
        if request.method not in _SAFE_HTTP_METHODS:
            csrf_header = request.headers.get("X-CSRF-Token")
            if not verify_csrf(session, csrf_header):
                logger.warning("event=csrf_validation_failed path=%s", request.url.path)
                raise HTTPException(status_code=403, detail="CSRF token missing or invalid")
        request.state.auth_user = {
            "id": _user.id,
            "username": _user.username,
            "role": _user.role,
        }
        if (
            _user.role == "viewer"
            and request.method not in _SAFE_HTTP_METHODS
            and not request.url.path.startswith("/api/dashboard/layout")
        ):
            logger.warning("event=rbac_denied role=viewer method=%s path=%s", request.method, request.url.path)
            raise HTTPException(status_code=403, detail="Viewer role is read-only")
        return

    logger.warning("event=api_auth_denied")
    raise HTTPException(status_code=401, detail="Invalid or missing API key")


def require_admin(request: Request) -> None:
    """Enforce Administrator role when API authentication is enabled."""
    if not settings.api_auth_enabled:
        return
    auth_user = getattr(request.state, "auth_user", None)
    role = auth_user.get("role") if isinstance(auth_user, dict) else None
    if role != "admin":
        logger.warning("event=rbac_admin_denied role=%s path=%s", role, request.url.path)
        raise HTTPException(status_code=403, detail="Administrator role required")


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
