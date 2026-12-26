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


def test_full_event_to_local_mock_webhook_retry_and_crash_before_commit(clean_database):
    """End-to-end verification: rule trigger -> outbox -> local HTTP mock server, 503 retry, and crash-before-commit."""
    from datetime import datetime, timedelta, timezone
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import json
    import threading
    from uuid import uuid4
    from app.models.notification_engine import NotificationChannel, NotificationDeliveryHistory, NotificationOutbox, NotificationRule
    from app.models.site import Site
    from app.services.notification_engine import evaluate_rules_for_event
    from app.services.operations_scheduler import run_due_notification_outbox_once

    received: list[dict] = []
    mode = {"status": 200}

    class MockHookHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if mode["status"] == 200:
                received.append(body)
            self.send_response(mode["status"])
            self.end_headers()

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), MockHookHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        with SessionLocal() as db:
            site = Site(code=f"e2e-{uuid4().hex[:6]}", name="E2E Mock Site")
            db.add(site)
            db.flush()
            ch = NotificationChannel(
                site_id=site.id,
                name="Local Mock Webhook",
                channel_type="webhook",
                enabled=True,
                config_json={"webhook_url": f"http://127.0.0.1:{port}/hook"},
            )
            db.add(ch)
            db.flush()
            rule = NotificationRule(
                site_id=site.id,
                name="E2E RCA Rule",
                enabled=True,
                event_types_json=["RCA_ROOT_CAUSE_DETECTED"],
                min_severity="warning",
                condition_json={},
                cooldown_seconds=0,
                channel_ids_json=[ch.id],
            )
            db.add(rule)
            db.commit()
            site_id = site.id

        # 1. Normal full path: event -> rule -> outbox -> scheduler -> mock server
        with SessionLocal() as db:
            out_ids = evaluate_rules_for_event(
                db,
                site_id=site_id,
                device_id=None,
                event_type="RCA_ROOT_CAUSE_DETECTED",
                severity="critical",
                title="Core Switch Down",
                message="Upstream link lost",
                payload={"group": "g1"},
            )
            db.commit()
            assert len(out_ids) == 1
            oid_1 = out_ids[0].id

        with SessionLocal() as db:
            summary = run_due_notification_outbox_once(db, allow_private_targets=True)
            assert summary["sent"] == 1
            row1 = db.get(NotificationOutbox, oid_1)
            assert row1.status == "sent"
            uid_1 = str(row1.outbox_uid)

        assert [r["outbox_uid"] for r in received] == [uid_1]

        # 2. Temporary receiver outage (503 -> backoff -> recovery 200)
        mode["status"] = 503
        with SessionLocal() as db:
            out_ids2 = evaluate_rules_for_event(
                db,
                site_id=site_id,
                device_id=None,
                event_type="RCA_ROOT_CAUSE_DETECTED",
                severity="critical",
                title="Distribution Switch Down",
                message="Packet loss 100%",
                payload={"group": "g2"},
            )
            db.commit()
            oid_2 = out_ids2[0].id

        with SessionLocal() as db:
            sum_fail = run_due_notification_outbox_once(db, allow_private_targets=True)
            assert sum_fail["failed"] == 1
            row2 = db.get(NotificationOutbox, oid_2)
            assert row2.status == "pending"
            assert row2.attempt_count == 1
            row2.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()

        mode["status"] = 200
        with SessionLocal() as db:
            sum_ok = run_due_notification_outbox_once(db, allow_private_targets=True)
            assert sum_ok["sent"] == 1
            row2 = db.get(NotificationOutbox, oid_2)
            assert row2.status == "sent"
            assert row2.attempt_count == 2
            uid_2 = str(row2.outbox_uid)

        assert [r["outbox_uid"] for r in received] == [uid_1, uid_2]

        # 3. Crash-before-commit after receiver returned 200 (at-least-once delivery, 0 data loss)
        with SessionLocal() as db:
            out_ids3 = evaluate_rules_for_event(
                db,
                site_id=site_id,
                device_id=None,
                event_type="RCA_ROOT_CAUSE_DETECTED",
                severity="critical",
                title="Crash Before Commit",
                message="Simulated worker crash after HTTP 200",
                payload={"group": "g3"},
            )
            db.commit()
            oid_3 = out_ids3[0].id

        with SessionLocal() as db_crash:
            claim_and_process_outbox_batch(
                db_crash,
                worker_id="crashing-worker",
                allow_private_targets=True,
            )
            # Simulate hard worker death before db_crash.commit()
            db_crash.rollback()

        with SessionLocal() as db:
            sum_rec = run_due_notification_outbox_once(db, allow_private_targets=True)
            assert sum_rec["sent"] == 1
            row3 = db.get(NotificationOutbox, oid_3)
            assert row3.status == "sent"
            uid_3 = str(row3.outbox_uid)

        # Receiver got uid_3 twice (at-least-once), zero messages lost
        assert received.count(next(r for r in received if r["outbox_uid"] == uid_3)) == 2
        assert {r["outbox_uid"] for r in received} == {uid_1, uid_2, uid_3}
    finally:
        server.shutdown()
        server.server_close()
