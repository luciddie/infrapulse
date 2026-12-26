"""Persistent Notification Rule Engine: SSRF guard, rule evaluation, and SKIP LOCKED delivery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import hmac
from ipaddress import ip_address
import json
import logging
import smtplib
import socket
import time
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.asset import DeviceGroupMember
from app.models.notification_engine import (
    NotificationChannel,
    NotificationDeliveryHistory,
    NotificationOutbox,
    NotificationRule,
)
from app.services.credentials import decrypt_credentials, encrypt_credentials

logger = logging.getLogger("infrapulse.notifications")

_SEVERITY_ORDER = {"info": 1, "warning": 2, "critical": 3}


class WebhookSSRFError(ValueError):
    """Raised when a webhook URL violates SSRF safety rules."""


def validate_webhook_url(url: str, *, allow_private_targets: bool = False) -> str:
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in ("https", "http"):
        raise WebhookSSRFError("Webhook URL must use https or http")
    if parsed.scheme == "http" and not allow_private_targets:
        raise WebhookSSRFError("Webhook URL must use https in production")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise WebhookSSRFError("Webhook URL missing hostname")
    if allow_private_targets:
        return raw
    if host in {"localhost", "metadata.google.internal"} or host.endswith(".local"):
        raise WebhookSSRFError("Webhook target host is blocked by SSRF policy")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as exc:
        raise WebhookSSRFError(f"Webhook hostname resolution failed: {host}") from exc
    for info in infos:
        addr_str = info[4][0]
        ip_obj = ip_address(addr_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise WebhookSSRFError(f"Webhook resolved to non-public IP: {addr_str}")
    return raw


def mask_channel_config(channel: NotificationChannel) -> dict[str, Any]:
    cfg = dict(channel.config_json or {})
    if "chat_id" in cfg and cfg["chat_id"]:
        val = str(cfg["chat_id"])
        cfg["chat_id_masked"] = f"***{val[-4:]}" if len(val) > 4 else "***"
    return cfg


def serialize_channel(channel: NotificationChannel) -> dict[str, Any]:
    return {
        "id": channel.id,
        "site_id": channel.site_id,
        "name": channel.name,
        "channel_type": channel.channel_type,
        "enabled": channel.enabled,
        "config": mask_channel_config(channel),
        "has_secrets": bool(channel.secrets_encrypted),
        "last_tested_at": channel.last_tested_at.isoformat() if channel.last_tested_at else None,
        "last_error": channel.last_error,
        "created_at": channel.created_at.isoformat() if channel.created_at else None,
    }


def serialize_rule(rule: NotificationRule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "site_id": rule.site_id,
        "name": rule.name,
        "enabled": rule.enabled,
        "device_id": rule.device_id,
        "device_group_id": rule.device_group_id,
        "event_types": list(rule.event_types_json or []),
        "min_severity": rule.min_severity,
        "conditions": dict(rule.condition_json or {}),
        "cooldown_seconds": rule.cooldown_seconds,
        "channel_ids": list(rule.channel_ids_json or []),
        "created_at": rule.created_at.isoformat() if rule.created_at else None,
    }


def migrate_legacy_telegram_channel(db: Session) -> NotificationChannel | None:
    """Create a persistent Telegram channel from legacy env settings if enabled and missing."""
    if not (settings.telegram_enabled and settings.telegram_bot_token and settings.telegram_chat_id):
        return None
    existing = db.scalar(
        select(NotificationChannel).where(NotificationChannel.name == "Default Telegram").limit(1)
    )
    if existing is not None:
        return existing
    ch = NotificationChannel(
        site_id=None,
        name="Default Telegram",
        channel_type="telegram",
        enabled=True,
        config_json={"chat_id": settings.telegram_chat_id, "rate_limit_per_minute": 30},
        secrets_encrypted=encrypt_credentials({"bot_token": settings.telegram_bot_token}),
    )
    db.add(ch)
    db.flush()
    return ch


def evaluate_rules_for_event(
    db: Session,
    *,
    site_id: int | None,
    device_id: int | None,
    event_type: str,
    severity: str,
    title: str,
    message: str,
    payload: dict[str, Any] | None = None,
    maintenance_active: bool = False,
    now: datetime | None = None,
) -> list[NotificationOutbox]:
    ref = now or datetime.now(timezone.utc)
    stmt = select(NotificationRule).where(NotificationRule.enabled.is_(True))
    if site_id is not None:
        stmt = stmt.where(or_(NotificationRule.site_id == site_id, NotificationRule.site_id.is_(None)))
    else:
        stmt = stmt.where(NotificationRule.site_id.is_(None))
    rules = list(db.scalars(stmt.order_by(NotificationRule.id.asc())).all())
    if not rules:
        return []

    device_groups: set[int] = set()
    if device_id is not None:
        device_groups = set(
            db.scalars(
                select(DeviceGroupMember.group_id).where(DeviceGroupMember.device_id == device_id)
            ).all()
        )

    sev_rank = _SEVERITY_ORDER.get(severity, 1)
    enqueued: list[NotificationOutbox] = []

    for rule in rules:
        if rule.site_id is not None and rule.site_id != site_id:
            continue
        if rule.device_id is not None and rule.device_id != device_id:
            continue
        if rule.device_group_id is not None and rule.device_group_id not in device_groups:
            continue
        if rule.event_types_json and event_type not in rule.event_types_json:
            continue
        if sev_rank < _SEVERITY_ORDER.get(rule.min_severity, 2):
            continue
        cond = rule.condition_json or {}
        if maintenance_active and cond.get("respect_maintenance", True):
            continue

        channel_ids = [int(cid) for cid in (rule.channel_ids_json or []) if isinstance(cid, int)]
        if not channel_ids:
            continue

        channels = list(
            db.scalars(
                select(NotificationChannel).where(
                    NotificationChannel.id.in_(channel_ids),
                    NotificationChannel.enabled.is_(True),
                )
            ).all()
        )
        for ch in channels:
            if ch.site_id is not None and ch.site_id != site_id:
                continue
            dedup_key = f"rule:{rule.id}:ch:{ch.id}:dev:{device_id or 0}:ev:{event_type}"
            if rule.cooldown_seconds > 0:
                cutoff = ref - timedelta(seconds=rule.cooldown_seconds)
                recent = db.scalar(
                    select(NotificationOutbox.id).where(
                        NotificationOutbox.dedup_key == dedup_key,
                        NotificationOutbox.created_at >= cutoff,
                        NotificationOutbox.status.in_(["pending", "processing", "sent"]),
                    ).limit(1)
                )
                if recent is not None:
                    continue

            row = NotificationOutbox(
                site_id=site_id,
                rule_id=rule.id,
                channel_id=ch.id,
                device_id=device_id,
                event_type=event_type,
                severity=severity,
                dedup_key=dedup_key,
                title=title[:200],
                message=message,
                payload_json=payload or {},
                status="pending",
                attempt_count=0,
                max_attempts=5,
                next_attempt_at=ref,
            )
            db.add(row)
            enqueued.append(row)

    if enqueued:
        db.flush()
    return enqueued


def _send_telegram(cfg: dict[str, Any], secrets: dict[str, Any], outbox: NotificationOutbox) -> tuple[int, str | None]:
    bot_token = secrets.get("bot_token")
    chat_id = cfg.get("chat_id")
    if not bot_token or not chat_id:
        raise ValueError("Telegram bot_token or chat_id not configured")
    resp = httpx.post(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        json={"chat_id": chat_id, "text": f"[{outbox.severity.upper()}] {outbox.title}\n{outbox.message}"},
        timeout=10.0,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Telegram HTTP {resp.status_code}")
    return resp.status_code, None


def _send_webhook(
    cfg: dict[str, Any],
    secrets: dict[str, Any],
    outbox: NotificationOutbox,
    *,
    allow_private_targets: bool = False,
) -> tuple[int, str | None]:
    url = validate_webhook_url(str(cfg.get("webhook_url", "")), allow_private_targets=allow_private_targets)
    body = json.dumps(
        {
            "outbox_uid": str(outbox.outbox_uid),
            "site_id": outbox.site_id,
            "device_id": outbox.device_id,
            "event_type": outbox.event_type,
            "severity": outbox.severity,
            "title": outbox.title,
            "message": outbox.message,
            "payload": outbox.payload_json or {},
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-InfraPulse-Delivery-ID": str(outbox.outbox_uid),
    }
    secret = secrets.get("webhook_secret")
    if secret:
        sig = hmac.new(str(secret).encode("utf-8"), body, hashlib.sha256).hexdigest()
        headers["X-InfraPulse-Signature"] = f"sha256={sig}"
    resp = httpx.post(url, content=body, headers=headers, timeout=10.0)
    if resp.status_code >= 400:
        raise RuntimeError(f"Webhook HTTP {resp.status_code}")
    return resp.status_code, None


def _send_email(cfg: dict[str, Any], secrets: dict[str, Any], outbox: NotificationOutbox) -> tuple[int, str | None]:
    host = str(cfg.get("smtp_host", "")).strip()
    port = int(cfg.get("smtp_port", 587))
    from_addr = str(cfg.get("from_addr", "")).strip()
    to_addrs = cfg.get("to_addrs") or []
    if not host or not from_addr or not to_addrs:
        raise ValueError("SMTP host, from_addr, and to_addrs are required")
    msg = EmailMessage()
    msg["Subject"] = f"[InfraPulse {outbox.severity.upper()}] {outbox.title}"
    msg["From"] = from_addr
    msg["To"] = ", ".join(str(a) for a in to_addrs)
    msg.set_content(outbox.message)

    with smtplib.SMTP(host, port, timeout=10) as smtp:
        if cfg.get("smtp_tls", True):
            smtp.starttls()
        smtp_user = cfg.get("smtp_user")
        smtp_password = secrets.get("smtp_password")
        if smtp_user and smtp_password:
            smtp.login(str(smtp_user), str(smtp_password))
        smtp.send_message(msg)
    return 250, None


def deliver_single_outbox(
    db: Session,
    outbox: NotificationOutbox,
    *,
    senders: dict[str, Callable[[dict[str, Any], dict[str, Any], NotificationOutbox], tuple[int, str | None]]] | None = None,
    allow_private_targets: bool = False,
    now: datetime | None = None,
) -> str:
    ref = now or datetime.now(timezone.utc)
    ch = db.get(NotificationChannel, outbox.channel_id)
    if ch is None or not ch.enabled:
        outbox.status = "suppressed"
        outbox.last_error = "Channel disabled or missing"
        db.add(
            NotificationDeliveryHistory(
                outbox_id=outbox.id,
                site_id=outbox.site_id,
                channel_id=outbox.channel_id,
                attempt_number=outbox.attempt_count + 1,
                status="suppressed",
                error_message=outbox.last_error,
                attempted_at=ref,
            )
        )
        return "suppressed"

    cfg = dict(ch.config_json or {})
    rate_limit = int(cfg.get("rate_limit_per_minute", 60) or 60)
    recent_sent = int(
        db.scalar(
            select(func.count(NotificationDeliveryHistory.id)).where(
                NotificationDeliveryHistory.channel_id == ch.id,
                NotificationDeliveryHistory.status == "sent",
                NotificationDeliveryHistory.attempted_at >= ref - timedelta(minutes=1),
            )
        )
        or 0
    )
    if recent_sent >= rate_limit:
        outbox.status = "pending"
        outbox.next_attempt_at = ref + timedelta(seconds=30)
        db.add(
            NotificationDeliveryHistory(
                outbox_id=outbox.id,
                site_id=outbox.site_id,
                channel_id=ch.id,
                attempt_number=outbox.attempt_count + 1,
                status="rate_limited",
                error_message="Channel per-minute rate limit reached",
                attempted_at=ref,
            )
        )
        return "rate_limited"

    secrets = decrypt_credentials(ch.secrets_encrypted)
    t0 = time.monotonic()
    try:
        if senders and ch.channel_type in senders:
            code, _ = senders[ch.channel_type](cfg, secrets, outbox)
        elif ch.channel_type == "telegram":
            code, _ = _send_telegram(cfg, secrets, outbox)
        elif ch.channel_type == "webhook":
            code, _ = _send_webhook(cfg, secrets, outbox, allow_private_targets=allow_private_targets)
        elif ch.channel_type == "email":
            code, _ = _send_email(cfg, secrets, outbox)
        else:
            raise ValueError(f"Unsupported channel type: {ch.channel_type}")

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        outbox.attempt_count += 1
        outbox.status = "sent"
        outbox.sent_at = ref
        outbox.last_error = None
        db.add(
            NotificationDeliveryHistory(
                outbox_id=outbox.id,
                site_id=outbox.site_id,
                channel_id=ch.id,
                attempt_number=outbox.attempt_count,
                status="sent",
                response_code=code,
                latency_ms=elapsed_ms,
                attempted_at=ref,
            )
        )
        return "sent"
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        outbox.attempt_count += 1
        outbox.last_error = str(exc)[:500]
        if outbox.attempt_count >= outbox.max_attempts:
            outbox.status = "failed"
        else:
            backoff = min(3600, 15 * (2 ** (outbox.attempt_count - 1)))
            outbox.status = "pending"
            outbox.next_attempt_at = ref + timedelta(seconds=backoff)
        db.add(
            NotificationDeliveryHistory(
                outbox_id=outbox.id,
                site_id=outbox.site_id,
                channel_id=ch.id,
                attempt_number=outbox.attempt_count,
                status="failed",
                error_message=outbox.last_error,
                latency_ms=elapsed_ms,
                attempted_at=ref,
            )
        )
        return "failed"


def claim_and_process_outbox_batch(
    db: Session,
    *,
    worker_id: str,
    batch_size: int = 20,
    senders: dict[str, Callable[[dict[str, Any], dict[str, Any], NotificationOutbox], tuple[int, str | None]]] | None = None,
    allow_private_targets: bool = False,
    now: datetime | None = None,
) -> dict[str, int]:
    """Claim pending or stale-processing items using FOR UPDATE SKIP LOCKED (multi-worker safe)."""
    ref = now or datetime.now(timezone.utc)
    stale_cutoff = ref - timedelta(minutes=5)
    rows = list(
        db.scalars(
            select(NotificationOutbox)
            .where(
                or_(
                    (NotificationOutbox.status == "pending") & (NotificationOutbox.next_attempt_at <= ref),
                    (NotificationOutbox.status == "processing") & (NotificationOutbox.locked_at <= stale_cutoff),
                )
            )
            .order_by(NotificationOutbox.id.asc())
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        ).all()
    )
    counts = {"claimed": len(rows), "sent": 0, "failed": 0, "suppressed": 0, "rate_limited": 0}
    for row in rows:
        row.status = "processing"
        row.locked_by = worker_id
        row.locked_at = ref
        res = deliver_single_outbox(
            db,
            row,
            senders=senders,
            allow_private_targets=allow_private_targets,
            now=ref,
        )
        if res in counts:
            counts[res] += 1
    db.flush()
    return counts
