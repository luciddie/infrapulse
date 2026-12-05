# Storage Management and Data Retention

Retention is disabled by default. This revision exposes read-only analysis only: Apply remains blocked for every dataset pending destructive-path and concurrency validation. No HTTP deletion endpoint exists.

## Configuration

Apply database migrations in a maintenance window after taking a verified database backup. Migration e7f8a9b0c1d2 creates retention_runs and history indexes. Index creation can block writers on large tables; measure the migration in staging first.

Enable API authentication and configure the application environment, for example:

```dotenv
RETENTION_POLICY_JSON='{"enabled":true,"mode":"dry_run","interval_seconds":3600,"batch_size":100,"datasets":[{"dataset":"health_checks","retention_days":30,"keep_latest":100}]}'
```

Restart the application. Each dataset must be explicitly configured. The independent scheduler waits a full interval after startup or leadership acquisition, then rotates one dataset per interval. Leadership is session-based, status is local to the responding process. Preview does not persist run records. Restart resets local scheduler state.

Minimum retention: health/service checks 30 days and latest 100, interface samples 30 days and latest 512, collection runs 30 days and latest 10, resolved incidents 180 days, configuration archives 90 days and latest 10 successful per device, backup attempts 90 days, maintenance history 180 days. Extra protection may retain significantly more data.

## Read-only API

All endpoints require enabled API authentication and a valid X-API-Key. Successful storage responses use no-store.

- GET /api/storage/policy
- GET /api/storage/summary
- GET /api/storage/status
- GET /api/storage/preview/{dataset}
- GET /api/storage/runs?dataset=health_checks&limit=20&offset=0

Obsidian Storage Management shows tracked table sizes, estimated row counts, configuration, local scheduler state, bounded previews and committed audit history. Preview requires an enabled configured dataset and returns at most the batch limit (1–500). A full batch means more candidates may exist, not an exact total. No row contents, credentials or archive plaintext are returned.

## Protections and limitations

Active incidents, latest-N checks, enabled port rules, unresolved notifications, referenced archives, unevaluated backups and maintenance audit evidence have conservative protections. Continuous diff chains can prevent archive eligibility. Suppression audit is excluded from automatic cleanup. Backup capacity limits may still be reached. Preview is advisory and does not reserve rows.

The internal simple-history executor is not enabled. Its coarse table locks and atomic audit transaction require integration and contention testing before any activation. Complex datasets are preview-only. Do not bypass the apply allowlist.

PostgreSQL relation sizes include allocated storage and indexes, not the entire database or free disk capacity. Row estimates depend on statistics. Deleting rows would not guarantee immediate disk reclamation. No automatic VACUUM FULL or filesystem cleanup is performed.

To disable retention, set RETENTION_POLICY_JSON to '{"enabled":false}' and restart. Downgrading the migration drops retention audit metadata and its added indexes; export any required audit records first. This feature is not a substitute for backups.
