"""Persistent Notification Channels, Rule Builder, Outbox, and Delivery History API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.notification_engine import (
    NotificationChannel,
    NotificationDeliveryHistory,
    NotificationOutbox,
    NotificationRule,
)
from app.security import ensure_site_access, get_allowed_site_ids
from app.services.credentials import encrypt_credentials
from app.services.notification_engine import (
    WebhookSSRFError,
    claim_and_process_outbox_batch,
    deliver_single_outbox,
    migrate_legacy_telegram_channel,
    serialize_channel,
    serialize_rule,
    validate_webhook_url,
)

router = APIRouter(prefix="/api/notification-engine", tags=["Notification Engine"])


class ChannelCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    channel_type: Literal["telegram", "email", "webhook"]
    site_id: int | None = Field(default=None, ge=1)
    enabled: bool = True
    config: dict = Field(default_factory=dict)
    secrets: dict = Field(default_factory=dict)


class ChannelPatchRequest(BaseModel):
    enabled: bool | None = None
    config: dict | None = None
    secrets: dict | None = None


class RuleCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    site_id: int | None = Field(default=None, ge=1)
    enabled: bool = True
    device_id: int | None = Field(default=None, ge=1)
    device_group_id: int | None = Field(default=None, ge=1)
    event_types: list[str] = Field(default_factory=list, max_length=32)
    min_severity: Literal["info", "warning", "critical"] = "warning"
    conditions: dict = Field(default_factory=dict)
    cooldown_seconds: int = Field(default=300, ge=0, le=86400)
    channel_ids: list[int] = Field(default_factory=list, max_length=32)


class RulePatchRequest(BaseModel):
    enabled: bool | None = None
    event_types: list[str] | None = Field(default=None, max_length=32)
    min_severity: Literal["info", "warning", "critical"] | None = None
    conditions: dict | None = None
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86400)
    channel_ids: list[int] | None = Field(default=None, max_length=32)


class ChannelTestRequest(BaseModel):
    title: str = Field(default="InfraPulse Notification Test", max_length=200)
    message: str = Field(default="Synthetic test delivery from Notification Engine.", max_length=1000)
    dry_run: bool = True


@router.get("/channels")
def list_channels(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    migrate_legacy_telegram_channel(db)
    stmt = select(NotificationChannel).order_by(NotificationChannel.id.asc())
    if site_id is not None:
        stmt = stmt.where(NotificationChannel.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(NotificationChannel.site_id.in_(allowed))
    rows = list(db.scalars(stmt).all())
    return {"channels": [serialize_channel(c) for c in rows]}


@router.post("/channels", status_code=201)
def create_channel(payload: ChannelCreateRequest, request: Request, db: Session = Depends(get_db)):
    if payload.site_id is not None:
        ensure_site_access(request, db, payload.site_id)
    if payload.channel_type == "webhook":
        try:
            validate_webhook_url(str(payload.config.get("webhook_url", "")))
        except WebhookSSRFError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
    ch = NotificationChannel(
        site_id=payload.site_id,
        name=payload.name.strip(),
        channel_type=payload.channel_type,
        enabled=payload.enabled,
        config_json=payload.config,
        secrets_encrypted=encrypt_credentials(payload.secrets) if payload.secrets else None,
    )
    db.add(ch)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Channel name already exists") from exc
    db.refresh(ch)
    return {"channel": serialize_channel(ch)}


@router.patch("/channels/{channel_id}")
def patch_channel(
    channel_id: int,
    payload: ChannelPatchRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ch = db.get(NotificationChannel, channel_id)
    if ch is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    ensure_site_access(request, db, ch.site_id)
    if payload.enabled is not None:
        ch.enabled = payload.enabled
    if payload.config is not None:
        if ch.channel_type == "webhook":
            try:
                validate_webhook_url(str(payload.config.get("webhook_url", "")))
            except WebhookSSRFError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
        ch.config_json = payload.config
    if payload.secrets is not None:
        ch.secrets_encrypted = encrypt_credentials(payload.secrets)
    db.commit()
    db.refresh(ch)
    return {"channel": serialize_channel(ch)}


@router.post("/channels/{channel_id}/test")
def test_channel(
    channel_id: int,
    payload: ChannelTestRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ch = db.get(NotificationChannel, channel_id)
    if ch is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    ensure_site_access(request, db, ch.site_id)
    now = datetime.now(timezone.utc)
    if payload.dry_run:
        ch.last_tested_at = now
        ch.last_error = None
        db.commit()
        return {"ok": True, "dry_run": True, "channel_id": ch.id}
    outbox = NotificationOutbox(
        site_id=ch.site_id,
        rule_id=None,
        channel_id=ch.id,
        device_id=None,
        event_type="TEST_NOTIFICATION",
        severity="info",
        dedup_key=f"test:{ch.id}:{int(now.timestamp())}",
        title=payload.title,
        message=payload.message,
        payload_json={"test": True},
        status="pending",
        attempt_count=0,
        max_attempts=1,
        next_attempt_at=now,
    )
    db.add(outbox)
    db.flush()
    status = deliver_single_outbox(db, outbox, now=now)
    ch.last_tested_at = now
    ch.last_error = outbox.last_error
    db.commit()
    return {"ok": status == "sent", "status": status, "error": outbox.last_error}


@router.get("/rules")
def list_rules(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(NotificationRule).order_by(NotificationRule.id.asc())
    if site_id is not None:
        stmt = stmt.where(NotificationRule.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(NotificationRule.site_id.in_(allowed))
    rows = list(db.scalars(stmt).all())
    return {"rules": [serialize_rule(r) for r in rows]}


@router.post("/rules", status_code=201)
def create_rule(payload: RuleCreateRequest, request: Request, db: Session = Depends(get_db)):
    if payload.site_id is not None:
        ensure_site_access(request, db, payload.site_id)
    rule = NotificationRule(
        site_id=payload.site_id,
        name=payload.name.strip(),
        enabled=payload.enabled,
        device_id=payload.device_id,
        device_group_id=payload.device_group_id,
        event_types_json=payload.event_types,
        min_severity=payload.min_severity,
        condition_json=payload.conditions,
        cooldown_seconds=payload.cooldown_seconds,
        channel_ids_json=payload.channel_ids,
    )
    db.add(rule)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Rule name already exists") from exc
    db.refresh(rule)
    return {"rule": serialize_rule(rule)}


@router.patch("/rules/{rule_id}")
def patch_rule(rule_id: int, payload: RulePatchRequest, request: Request, db: Session = Depends(get_db)):
    rule = db.get(NotificationRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    ensure_site_access(request, db, rule.site_id)
    if payload.enabled is not None:
        rule.enabled = payload.enabled
    if payload.event_types is not None:
        rule.event_types_json = payload.event_types
    if payload.min_severity is not None:
        rule.min_severity = payload.min_severity
    if payload.conditions is not None:
        rule.condition_json = payload.conditions
    if payload.cooldown_seconds is not None:
        rule.cooldown_seconds = payload.cooldown_seconds
    if payload.channel_ids is not None:
        rule.channel_ids_json = payload.channel_ids
    db.commit()
    db.refresh(rule)
    return {"rule": serialize_rule(rule)}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, request: Request, db: Session = Depends(get_db)):
    rule = db.get(NotificationRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    ensure_site_access(request, db, rule.site_id)
    db.delete(rule)
    db.commit()
    return {"deleted": True, "id": rule_id}


@router.get("/outbox")
def list_outbox(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    status: Literal["pending", "processing", "sent", "failed", "suppressed"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(NotificationOutbox).order_by(NotificationOutbox.id.desc()).limit(limit)
    if site_id is not None:
        stmt = stmt.where(NotificationOutbox.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(NotificationOutbox.site_id.in_(allowed))
    if status is not None:
        stmt = stmt.where(NotificationOutbox.status == status)
    rows = list(db.scalars(stmt).all())
    return {
        "outbox": [
            {
                "id": r.id,
                "outbox_uid": str(r.outbox_uid),
                "site_id": r.site_id,
                "rule_id": r.rule_id,
                "channel_id": r.channel_id,
                "device_id": r.device_id,
                "event_type": r.event_type,
                "severity": r.severity,
                "title": r.title,
                "status": r.status,
                "attempt_count": r.attempt_count,
                "max_attempts": r.max_attempts,
                "next_attempt_at": r.next_attempt_at.isoformat() if r.next_attempt_at else None,
                "last_error": r.last_error,
                "sent_at": r.sent_at.isoformat() if r.sent_at else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/delivery-history")
def list_delivery_history(
    request: Request,
    site_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    allowed = get_allowed_site_ids(request, db)
    if site_id is not None:
        ensure_site_access(request, db, site_id)
    stmt = select(NotificationDeliveryHistory).order_by(NotificationDeliveryHistory.id.desc()).limit(limit)
    if site_id is not None:
        stmt = stmt.where(NotificationDeliveryHistory.site_id == site_id)
    if allowed is not None:
        stmt = stmt.where(NotificationDeliveryHistory.site_id.in_(allowed))
    rows = list(db.scalars(stmt).all())
    return {
        "history": [
            {
                "id": h.id,
                "outbox_id": h.outbox_id,
                "site_id": h.site_id,
                "channel_id": h.channel_id,
                "attempt_number": h.attempt_number,
                "status": h.status,
                "response_code": h.response_code,
                "error_message": h.error_message,
                "latency_ms": h.latency_ms,
                "attempted_at": h.attempted_at.isoformat() if h.attempted_at else None,
            }
            for h in rows
        ]
    }


@router.post("/outbox/process")
def trigger_outbox_processing(db: Session = Depends(get_db)):
    summary = claim_and_process_outbox_batch(db, worker_id="api-manual")
    db.commit()
    return summary
