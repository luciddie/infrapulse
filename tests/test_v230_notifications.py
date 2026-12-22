"""Phase 2A Notification Rule Engine tests: SSRF, secrets, multi-worker SKIP LOCKED, and site RBAC."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.auth import User
from app.models.notification_engine import (
    NotificationChannel,
    NotificationDeliveryHistory,
    NotificationOutbox,
    NotificationRule,
)
from app.models.site import Site, UserSiteScope
from app.services.auth import hash_password
from app.services.change_stream import record_infrastructure_change
from app.services.notification_engine import (
    WebhookSSRFError,
    claim_and_process_outbox_batch,
    evaluate_rules_for_event,
    validate_webhook_url,
)

client = TestClient(app)


def test_webhook_ssrf_blocks_private_and_metadata_targets():
    for bad in (
        "http://127.0.0.1:8080/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/hook",
        "https://192.168.1.1/hook",
        "ftp://example.com/hook",
    ):
        try:
            validate_webhook_url(bad)
            raise AssertionError(f"Expected WebhookSSRFError for {bad}")
        except WebhookSSRFError:
            pass


def test_notification_engine_dedup_retry_backoff_and_mock_delivery():
    sent_calls: list[tuple[str, str]] = []
    fail_mode = {"fail": True}

    def mock_webhook(cfg, secrets, outbox):
        if fail_mode["fail"]:
            raise RuntimeError("Mock 503 temporary error")
        sent_calls.append((cfg["webhook_url"], outbox.title))
        return 200, None

    with SessionLocal.begin() as db:
        site_a = Site(code="notif-a", name="Notif Site A")
        site_b = Site(code="notif-b", name="Notif Site B")
        db.add_all([site_a, site_b])
        db.flush()

        ch_a = NotificationChannel(
            site_id=site_a.id,
            name="Site A Webhook",
            channel_type="webhook",
            enabled=True,
            config_json={"webhook_url": "https://hooks.example.invalid/site-a", "rate_limit_per_minute": 30},
        )
        db.add(ch_a)
        db.flush()

        rule_a = NotificationRule(
            site_id=site_a.id,
            name="Site A Offline Rule",
            enabled=True,
            event_types_json=["DEVICE_OFFLINE"],
            min_severity="warning",
            cooldown_seconds=300,
            channel_ids_json=[ch_a.id],
            condition_json={"respect_maintenance": True},
        )
        db.add(rule_a)
        db.flush()

        # Event on Site B must NOT trigger Site A rule
        ev_b = evaluate_rules_for_event(
            db,
            site_id=site_b.id,
            device_id=None,
            event_type="DEVICE_OFFLINE",
            severity="warning",
            title="Site B down",
            message="Site B msg",
        )
        assert ev_b == []

        # Event on Site A enqueues 1 outbox item; duplicate within cooldown is suppressed
        ev_a1 = evaluate_rules_for_event(
            db,
            site_id=site_a.id,
            device_id=None,
            event_type="DEVICE_OFFLINE",
            severity="warning",
            title="Site A down",
            message="Site A msg",
        )
        ev_a2 = evaluate_rules_for_event(
            db,
            site_id=site_a.id,
            device_id=None,
            event_type="DEVICE_OFFLINE",
            severity="warning",
            title="Site A down again",
            message="Site A msg",
        )
        assert len(ev_a1) == 1
        assert len(ev_a2) == 0

        # Worker 1 attempts delivery -> fails with exponential backoff
        res1 = claim_and_process_outbox_batch(
            db, worker_id="worker-1", senders={"webhook": mock_webhook}
        )
        assert res1["claimed"] == 1
        assert res1["failed"] == 1
        outbox_row = db.get(NotificationOutbox, ev_a1[0].id)
        assert outbox_row.status == "pending"
        assert outbox_row.attempt_count == 1
        assert outbox_row.next_attempt_at > datetime.now(timezone.utc)

        # Retry succeeds when mock endpoint recovers (simulating future time past backoff)
        fail_mode["fail"] = False
        res2 = claim_and_process_outbox_batch(
            db,
            worker_id="worker-2",
            senders={"webhook": mock_webhook},
            now=datetime.now(timezone.utc) + timedelta(minutes=2),
        )
        assert res2["sent"] == 1
        assert len(sent_calls) == 1

        # Second worker claiming right after gets 0 items (no duplicate delivery)
        res3 = claim_and_process_outbox_batch(
            db,
            worker_id="worker-3",
            senders={"webhook": mock_webhook},
            now=datetime.now(timezone.utc) + timedelta(minutes=2),
        )
        assert res3["claimed"] == 0


def test_notification_secrets_and_site_rbac_isolation(monkeypatch):
    monkeypatch.setattr(settings, "api_auth_enabled", True)
    monkeypatch.setattr(settings, "api_key", None)

    with SessionLocal.begin() as db:
        op_a = User(
            username="notif_op_a",
            display_name="Notif Op A",
            password_hash=hash_password("NotifPass123!"),
            role="operator",
            is_active=True,
        )
        site_a = Site(code="n-alpha", name="N Alpha")
        site_b = Site(code="n-beta", name="N Beta")
        db.add_all([op_a, site_a, site_b])
        db.flush()
        db.add(UserSiteScope(user_id=op_a.id, site_id=site_a.id))
        ch_b = NotificationChannel(
            site_id=site_b.id,
            name="Beta Telegram",
            channel_type="telegram",
            enabled=True,
            config_json={"chat_id": "-100999888"},
        )
        db.add(ch_b)
        db.flush()
        site_a_id, site_b_id, ch_b_id = site_a.id, site_b.id, ch_b.id

    c = TestClient(app)
    csrf0 = c.get("/api/auth/status").json()["csrf_token"]
    assert c.post(
        "/api/auth/login",
        json={"username": "notif_op_a", "password": "NotifPass123!"},
        headers={"X-CSRF-Token": csrf0},
    ).status_code == 200
    csrf = c.get("/api/auth/status").json()["csrf_token"]

    # Operator A creates Site A channel; secret must never be returned in response
    r_ch = c.post(
        "/api/notification-engine/channels",
        json={
            "name": "Alpha Email",
            "channel_type": "email",
            "site_id": site_a_id,
            "config": {"smtp_host": "smtp.example.invalid", "from_addr": "a@example.invalid", "to_addrs": ["b@example.invalid"]},
            "secrets": {"smtp_password": "super-secret-password"},
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ch.status_code == 201
    body_text = r_ch.text
    assert "super-secret-password" not in body_text
    assert r_ch.json()["channel"]["has_secrets"] is True

    # SSRF attempt via API returns 403
    r_ssrf = c.post(
        "/api/notification-engine/channels",
        json={
            "name": "Evil SSRF",
            "channel_type": "webhook",
            "site_id": site_a_id,
            "config": {"webhook_url": "http://127.0.0.1:8000/internal"},
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ssrf.status_code == 403

    # Site B channels & rules are forbidden (403)
    assert c.get(f"/api/notification-engine/channels?site_id={site_b_id}").status_code == 403
    assert c.post(f"/api/notification-engine/channels/{ch_b_id}/test", json={"dry_run": True}, headers={"X-CSRF-Token": csrf}).status_code == 403
