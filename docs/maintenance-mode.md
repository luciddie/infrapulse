# Maintenance Mode

Maintenance windows suppress scoped incident notifications without pausing checks, metrics, incident tracking, VLAN inventory, backups or configuration comparisons.

## Enable

Apply Alembic migrations through d6e7f8a9b0c1 before starting the new application. Configure the API authentication key securely and set MAINTENANCE_ENABLED=true in the application environment. It defaults to false. API authentication must be enabled. Restart the application to apply settings. All instances sharing a database must use consistent settings.

## Schedule and cancel

In Obsidian, open Maintenance, enter the device inventory UUID or select a device group, set the start (or immediate start), end and reason, review the scope and confirm. Group membership is captured at creation; later group edits do not change targets. Time input uses local time and the confirmation displays UTC. Refresh to see server-derived state. Review open incidents after work ends. Cancellation does not replay suppressed events or close incidents. No edit, delete, indefinite or global mute exists.

Limits: 7 days duration, 90 days future scheduling, 256 devices per window, 128 active/scheduled windows, 4096 retained windows, 100000 suppression audit records. Limits fail explicitly. Retention is planned separately. Use non-sensitive reasons, never credentials.

## API

All endpoints require enabled API authentication and X-API-Key. Successful responses are no-store. Reads remain available when maintenance is disabled; writes return 409.

- GET /api/maintenance/summary (optional device_uid)
- GET /api/maintenance/windows (state, device_uid, limit 1–50, offset 0–1000000)
- GET /api/maintenance/windows/{window_uid}
- POST /api/maintenance/windows
- POST /api/maintenance/windows/{window_uid}/cancel
- GET /api/maintenance/suppressions (device_uid, window_uid, event_kind, limit 1–200, offset 0–1000000)

Example body for POST /api/maintenance/windows (replace placeholder UUID and timestamps with actual authorized inventory and future values):

```json
{"target_type":"device","device_uid":"12345678-1234-4234-8234-123456789abc","starts_at":null,"ends_at":"2026-12-06T15:00:00Z","reason":"Firmware maintenance"}
```

For groups use target_type=group and integer group_id instead of device_uid. Null starts_at means immediate server-side start. Explicit dates must include an offset. Intervals include start and exclude end or cancellation. A cancelled scheduled window never takes effect. Creation is not idempotent; if a request times out, inspect history before retrying. Cancellation is idempotent.

## Notification policy

ICMP, TCP and HTTP incident opening and recovery notifications, port incident opening and recovery, and configuration drift notifications are scoped by device UUID and trusted event time. Drift event time is archive completion, not the actual change time. Policy also checks delivery time. Historical coverage survives cancellation and expiration. Overlaps form a union. Suppressed outbox records are terminal and never replayed, even after disabling maintenance. Monitoring and incident history continue. Audit contains identifiers and timestamps, not notification bodies. Security events and generic untyped sends are outside scope.

Policy errors block unclassified delivery; outbox failures may be recorded as failed, and immediate notification failures are logged. Audit capacity exhaustion can cause loss of notifications; monitor the summary and logs. Existing port/drift freshness and expiry rules still apply. No strict guarantee against a window changing between the final check and external HTTP. No synthetic re-alert at window end. Review open incidents manually. Tests mock network and Telegram; validate in an authorized lab before production.

## Rollback

Downgrade converts suppressed port/drift notifications to expired, not pending. Further downgrade removes suppression audit, targets and windows. Back up the database before migration or rollback. The shared API key does not identify individual operators or provide RBAC.
