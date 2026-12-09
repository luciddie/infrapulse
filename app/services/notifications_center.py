"""Unified Notifications Center with deduplication, cooldown, and maintenance suppression."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading

from app.config import settings

SUPPORTED_EVENT_TYPES = (
    "device_offline",
    "device_recovered",
    "switch_port_down",
    "high_latency",
    "packet_loss",
    "new_device",
    "ip_conflict",
    "mac_movement",
    "configuration_drift",
)

SUPPORTED_CHANNELS = ("internal", "telegram", "email", "webhook")


class NotificationCenter:
    """In-memory + policy-aware notification dispatcher with cooldown and deduplication."""

    def __init__(self, max_history: int = 500) -> None:
        self._lock = threading.Lock()
        self._history: list[dict] = []
        self._last_sent: dict[str, datetime] = {}
        self._max_history = max_history

    def reset(self) -> None:
        with self._lock:
            self._history.clear()
            self._last_sent.clear()

    def channel_status(self) -> list[dict]:
        tg_configured = bool(
            settings.telegram_enabled
            and settings.telegram_bot_token
            and settings.telegram_chat_id
        )
        return [
            {"channel": "internal", "enabled": True, "configured": True, "target_masked": "in-app"},
            {
                "channel": "telegram",
                "enabled": bool(settings.telegram_enabled),
                "configured": tg_configured,
                "target_masked": "***" if settings.telegram_chat_id else None,
            },
            {"channel": "email", "enabled": False, "configured": False, "target_masked": None},
            {"channel": "webhook", "enabled": False, "configured": False, "target_masked": None},
        ]

    def dispatch(
        self,
        *,
        event_type: str,
        channel: str,
        title: str,
        message: str,
        dedup_key: str | None = None,
        cooldown_seconds: int = 300,
        maintenance_active: bool = False,
        dry_run: bool = False,
    ) -> dict:
        if event_type not in SUPPORTED_EVENT_TYPES:
            raise ValueError(f"Unsupported notification event_type: {event_type}")
        if channel not in SUPPORTED_CHANNELS:
            raise ValueError(f"Unsupported notification channel: {channel}")

        now = datetime.now(timezone.utc)
        key = dedup_key or f"{channel}:{event_type}:{title}"

        with self._lock:
            if maintenance_active:
                record = {
                    "timestamp": now.isoformat(),
                    "event_type": event_type,
                    "channel": channel,
                    "title": title,
                    "status": "suppressed_maintenance",
                    "dedup_key": key,
                    "dry_run": dry_run,
                }
                self._append(record)
                return record

            prev = self._last_sent.get(key)
            if not dry_run and prev is not None and (now - prev) < timedelta(seconds=cooldown_seconds):
                record = {
                    "timestamp": now.isoformat(),
                    "event_type": event_type,
                    "channel": channel,
                    "title": title,
                    "status": "suppressed_cooldown",
                    "dedup_key": key,
                    "dry_run": dry_run,
                }
                self._append(record)
                return record

            if channel != "internal" and not dry_run:
                status_entry = next(
                    (c for c in self.channel_status() if c["channel"] == channel),
                    {"configured": False},
                )
                if not status_entry["configured"]:
                    record = {
                        "timestamp": now.isoformat(),
                        "event_type": event_type,
                        "channel": channel,
                        "title": title,
                        "status": "skipped_unconfigured",
                        "dedup_key": key,
                        "dry_run": dry_run,
                    }
                    self._append(record)
                    return record

            if not dry_run:
                self._last_sent[key] = now

            record = {
                "timestamp": now.isoformat(),
                "event_type": event_type,
                "channel": channel,
                "title": title,
                "message": message,
                "status": "sent_dry_run" if dry_run else "recorded",
                "dedup_key": key,
                "dry_run": dry_run,
            }
            self._append(record)
            return record

    def _append(self, record: dict) -> None:
        self._history.insert(0, record)
        if len(self._history) > self._max_history:
            del self._history[self._max_history :]

    def list_history(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return list(self._history[:limit])


notification_center = NotificationCenter()
