# Configuration Diff

Configuration Changes in Obsidian shows observed differences between encrypted RouterOS snapshots. See [configuration backups](configuration-backups.md) and [design](configuration-diff-design.md).

## Enable

Apply Alembic migrations through e1f2a3b4c5d6. Configure the Collection Scheduler and Configuration Backup Scheduler, including API authentication, network policy, explicit authorized targets, TLS and the archive keyring. In the private collection environment file or existing collection Secret, set:

```dotenv
CONFIGURATION_DRIFT_ENABLED=true
CONFIGURATION_DRIFT_NOTIFICATIONS_ENABLED=false
```

Both flags default to false. Drift requires enabled backups. Notifications also require the existing Telegram configuration and explicit opt-in. Restart to apply configuration. Do not commit credentials or keyring values.

## Evaluation

The leader processes at most one pending archive per 60 seconds, oldest first, for configured backup device UUIDs. Collection work can delay evaluation. Each successful archive is compared to the immediate preceding successful archive of the same device, even when that predecessor has no successful comparison. The first valid archive is a baseline. No network reads or writes are performed during comparison.

Both archives must authenticate and match UUID, expected IPv4 address and supported schema version. Overlapping or reversed captures are incompatible. Equal rows cancel with multiplicity; only unique logical keys are matched as modifications. Ambiguous changes, renames, address replacements and VLAN regrouping may be additions/removals. Counts are per observed row, not distinct network incidents.

Baseline, incompatible and error records have no comparable counts in HTTP. Missing keys or malformed data are not interpreted as unchanged. Permanent comparison errors are retained and not automatically recalculated; transient database failures leave archives pending. No operator retry endpoint exists.

## Operator CLI

```bash
python -m app.backup_cli compare OLD_UUID NEW_UUID
mkdir -m 700 private
python -m app.backup_cli compare OLD_UUID NEW_UUID --output private/diff.json --allow-plaintext
```

Replace placeholders with actual archive UUIDs. The keyring must retain the keys for both archives. Standard output contains counts and archive IDs only. Detailed values are exported only on explicit consent to a new POSIX private file (0600), in an operator-owned directory (0700). No overwrite. Protect plaintext exports on a trusted encrypted filesystem.

## API and UI

GET /api/configuration-diffs, /api/configuration-diffs/summary and /api/configuration-diffs/{current_archive_uid}. Authentication must be enabled even in development. Responses use no-store. Lists accept device_uid, status, limit (1–200) and offset (0–1000000). Summary accepts device_uid. Configuration Changes provides counts by status, server-side filters and expandable resource counts. The configured evaluation flag is not a live health indicator. No HTTP decryption, arbitrary comparison, remediation or restore.

## Telegram

Enable CONFIGURATION_DRIFT_NOTIFICATIONS_ENABLED only when the configured Telegram destination is approved for infrastructure change-count metadata. A notification is queued atomically with a new changed result only when the capture finished after process activation and within five minutes of evaluation. Restart resets the activation cutoff, so a recent unevaluated capture may intentionally not alert. Already queued notifications survive restart. Older historical comparisons are recorded without notifications.

Messages contain aggregate added/removed/modified counts, no IP addresses, UUIDs, names or values. One outbox row per current archive. At most one delivery per 30-second scheduler cycle, five attempts, retries after 30/120/300/900 seconds, 120-second lease, one-hour age limit. Scheduling delays may extend intervals. Network delivery happens outside database transactions. A crash or lease expiration can cause a duplicate, and expired or failed notifications can be lost; exactly-once delivery is not guaranteed. Disable notification delivery to stop new dispatches; already queued unexpired rows can resume if re-enabled.

## Limitations and rollback

Only selected static interface, bridge, VLAN and IPv4 observations are covered. Snapshots are non-atomic and cannot prove that the complete device configuration is unchanged. No physical RouterOS compatibility test or actual Telegram delivery is implied by mocked CI. The history retains archive foreign keys; future retention must remove notification and comparison dependencies before archive deletion. Downgrading below e1f2a3b4c5d6 deletes notification history; below d0e1f2a3b4c5 deletes comparison history. Preserve database and keyring separately before migration.
