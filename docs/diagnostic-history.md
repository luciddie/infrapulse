# Diagnostic history

Diagnostic history stores explicitly requested, server-generated snapshots in
PostgreSQL. Existing diagnostic GET endpoints remain read-only. Active probes
are subject to the existing authentication, confirmation, network policy and
admission controls. HTTP active probing remains unavailable.

## API

All endpoints require enabled API authentication and a valid API key.
Responses are not cacheable.

- POST /api/diagnostics/devices/{device_uid}/history
  with {"kind":"passive"} or {"kind":"correlation"} collects and saves a snapshot.
  For active diagnostics use {"kind":"active","probe":{"confirm":true}}.
  An optional service_id selects an inventory service. A successful save returns
  HTTP 201 and a versioned history entry. Rejected probes are not saved.
- GET /api/diagnostics/devices/{device_uid}/history lists saved entries newest
  first, ordered by created_at and run_uid. Optional filters: kind, since
  (inclusive), until (exclusive), limit (1-100, default 20), before (run_uid
  of the last entry on the previous page). Reuse the same filters for subsequent
  pages. Use timezone-aware timestamps. has_more indicates additional entries.
  A missing or mismatched cursor is rejected.
- GET /api/diagnostics/devices/{device_uid}/history/{run_uid} returns one entry
  or HTTP 404. History remains accessible by its historical device UUID even
  after inventory deletion.

Clients cannot supply arbitrary result payloads. Snapshot payloads use
schema_version=1. The underlying evidence and hypothesis limitations remain
applicable; a stored hypothesis is not a confirmed root cause.

## Storage and retention

Migration f8a9b0c1d2e3 creates diagnostic_runs and its indexes. Apply migrations
before using the endpoints. Downgrade drops the diagnostic history table
and its contents; do not downgrade a database containing required history.

The existing retention policy can explicitly include diagnostic_runs in
dry_run mode, with retention_days >= 30 and optional keep_latest (protected
per device UUID and diagnostic kind). Preview does not delete records.
Automatic apply for diagnostic_runs is intentionally unsupported until
destructive-path validation is complete. Retention is disabled by default;
30 days is a minimum preview threshold, not an automatic expiry guarantee.

## Validation

Use the disposable infrapulse_test database only. Apply migrations before
running tests/test_diagnostic_history.py and the diagnostic/retention regression
suites. Never run the test cleanup fixture against a production database.
