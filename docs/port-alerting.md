# Port alerting

Port alerting is disabled by default. It evaluates committed samples under collection scheduler leadership, not by probing devices. Enable the collection scheduler first (see collection-scheduler.md). Set PORT_ALERTS_ENABLED=true in the private collection environment (Compose overlay or Helm existing collection Secret), restart the application, and use an authenticated API. Notification delivery additionally requires PORT_ALERT_NOTIFICATIONS_ENABLED=true and the existing TELEGRAM_ENABLED, TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID settings in the application runtime. Never commit those credentials. In base Compose, explicit environment entries override env_file entries for TELEGRAM_*; set them in the invoking deployment environment. Do not send test messages to production recipients.

## Provision a rule

Use the trusted Python operator environment with the correct database and migrated schema. Inspect the inventory and interface records first. Example for an authorized lab only; substitute the actual UUID, collector, interface key, exact name and lowercase MAC (None only when the stored MAC is absent).

```python
from app.database import SessionLocal
from app.repositories.port_alerts import create_rule
from app.services.port_alert_rules import PortAlertRule

rule = PortAlertRule(
    device_uid="12345678-1234-4234-8234-123456789abc",
    collector="snmp",
    interface_key="1",
    expected_name="ether1",
    expected_mac=None,
    kind="link_down",
    enabled=True,
)
with SessionLocal.begin() as db:
    create_rule(db, rule)
```

No historical replay before rule creation. Use fresh observations after enabling. Rule identities must not be edited in place; preserve history. To disable a rule, an authorized database operator can set enabled=false under a row lock; to re-enable, also reset evaluate_after to the current UTC time. Open incidents remain open until sufficient fresh recovery evidence. Disabling a rule stops evaluation, not necessarily delivery of already queued events; disable global port notifications to suspend delivery.

## Evidence

Link-down requires a preceding up baseline and two consecutive down observations, with admin up. Recovery requires two up observations. Flapping defaults to four transitions within ten minutes; recovery needs a full fresh window and a currently up port. Utilization defaults to 85% opening and below 70% recovery over three intervals. Error/discard thresholds are explicit in units per second, evaluated by maximum direction. Missing data, gaps beyond max_gap_seconds, identity changes and administrative shutdown do not imply outages. Estimated rates are opt-in. RouterOS speed may be unavailable, preventing utilization estimates. Choose polling intervals appropriate to the rules.

The evaluator checks at most 256 enabled rules, with at most 512 samples per rule. It evaluates the latest fresh observation rather than replaying every missed transition. Short outages or intervening transitions may be missed. Scheduling shares the sequential collection worker; 30 seconds is a target delay, not a deadline.

## Notifications and API

A committed incident transition can enqueue a unique event. Up to five delivery attempts, with delays of 30, 120, 300 and 900 seconds, and a 120-second lease. Events expire after an hour from enqueueing. At-least-once attempts within limits, not guaranteed delivery or exactly-once semantics; a crash after remote acceptance can duplicate a message. Telegram credentials and destination remain environment-managed; the queued payload contains device UUID and interface name. Protect recipients and database access. Pending messages can be sent after restart or re-enabling notifications if still fresh.

Read-only endpoints: GET /api/port-alert-rules, GET /api/port-incidents, GET /api/port-incidents/summary, GET /api/port-incidents/{id}. The Obsidian Port Incidents view uses these endpoints. API key enforcement follows the existing application setting. No browser rule mutation or manual send endpoint.

## Migrations and verification

Upgrade with Alembic before starting the new application. Downgrading below b8c9d0e1f2a3 removes notification history; below a7b8c9d0e1f2 also removes rules and incident history. Back up the database first. CI uses disposable PostgreSQL and mocked browser/network responses. Live device and Telegram verification are separate.
