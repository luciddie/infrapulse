# Data Retention & Storage Management — v1.7

## Contract

Retention is disabled by default. It is an irreversible database history cleanup feature, not a backup or restore mechanism. Do not delete inventory, services, groups, rules, network profiles, open incidents, IP conflicts, current VLAN/topology observations, security audit or scan records in this release. Do not issue TRUNCATE, CASCADE deletion, VACUUM FULL, filesystem deletion, or arbitrary SQL from an API. No production activation by migration. Require explicit validated environment policy, API authentication, database backup and operator review before enabling deletion. Default to dry-run even when the scheduler is enabled.

## Proposed retention defaults

These are suggested operator policies, not active deletion settings. Age is measured in elapsed UTC time, with strict cutoff (<), never local calendar days.

- Health/service checks: 30 days, retain newest 100 checks per device/service and never fewer than the configured failure threshold. Protect checks used in active incident reasoning; conservatively skip subjects with open incidents.
- Interface samples: 30 days, retain newest 512 per interface; preserve evidence for enabled rule cursors, active incidents and current rate calculations. Skip interfaces with open port incidents or unevaluated evidence if eligibility cannot be proven.
- Completed collection runs: 30 days, keep latest 10 per device; never running work.
- Terminal port/drift notifications: 90 days; pending/sending always protected. Do not delete notification deduplication records independently while their parent event can be reprocessed. Port incidents and drift comparison lifecycle must be coordinated.
- Resolved device/service/port incidents: 180 days; preserve unresolved incidents and dependent notification evidence, and never affect current threshold calculations. Port notifications must be terminal before deleting a resolved parent.
- Configuration archives: 90 days, retain newest 10 successful archives per immutable device UUID (including latest baseline pair); only delete when no surviving comparison references either current or previous archive. Protect unevaluated archives, running attempts and pending/sending notifications. Remove expired comparison/terminal notification dependencies in a bounded coordinated transaction before eligible archive deletion. Never decrypt payloads for retention. Preserve archives with unknown or incompatible lineage unless eligibility is explicit. Do not remove archive attempts referenced by archives. Failed/completed orphan attempts may expire after 90 days; preserve running and recent attempts used by reservation interval.
- Maintenance audit/windows: 180 days after effective end or decision; preserve scheduled/active windows, referenced audit and recent historical coverage. Maintain sufficient historical coverage for every eligible pending notification and event-time evaluation; keep terminal suppression decisions until replay is impossible. No independent audit purge that could re-enable a suppressed event. Delete targets explicitly in the same transaction before eligible window removal.
- All unsupported tables remain outside policy; describe exclusions clearly.

Every category must have independent explicit opt-in and validated positive bounds. Do not enable a category until its dependency protection is implemented and tested. If evidence for safe deletion is missing, keep the row. Existing hard caps remain in force; retention does not guarantee capacity recovery.

## Execution

Use a typed allowlist of datasets and fixed SQLAlchemy statements, no dynamic table names from callers. Candidate selection and deletion are in the same short PostgreSQL transaction, with row locks, dependency revalidation, stable oldest-first ordering and bounded batches (default 100, max 500). Serialize retention workers with a dedicated advisory transaction lock; coordinate with existing maintenance creation/audit, collector, archive and outbox locks. Establish a consistent lock order before implementation. Use SKIP LOCKED only where skipped rows cannot cause false eligibility. Avoid holding locks during network I/O; no network I/O in retention.

Protect newest rows by parent identity; revalidate after parent locking. No deletion based solely on a stale dry-run preview. Treat unknown statuses, nullable timestamps, clock anomalies and unexpected foreign-key references conservatively. SQL errors roll back the batch; no partial success counts. Bounded statement/lock timeouts and fixed sanitized error codes. A batch that makes no progress must not spin.

Dry-run uses identical eligibility predicates, read-only transactions, bounded candidate counts, and no data mutations or persistent run records. Preview is advisory, not a reservation. Report capped counts, policy/cutoff and protected reasons, never expose archive payloads, notification bodies or credentials.

## Scheduling and audit

Independent opt-in retention scheduler, single leader across replicas, fixed delay, one bounded dataset batch per cycle, no catch-up burst, stop/leadership checks before dispatch. Dry-run is default. Explicit apply mode required in deployment settings, not a remote API switch. Record durable bounded apply-run metadata: run UUID, dataset, cutoff, mode, start/end, outcome, committed deleted count, sanitized failure code. No row contents. Keep audit history bounded without silently overwriting unreviewed records; if audit cannot be saved, do not delete. Capacity exhaustion requires explicit operator action. Report last run and next due as operational state, not guarantees.

## Storage visibility and REST

Authenticated read-only endpoints for effective configuration, bounded preview, history and storage summary. Require enabled API authentication even when retention disabled. Return no-store. No remotely callable apply/delete endpoint in this version. Prefer PostgreSQL relation size estimates and bounded counts, clearly distinguish logical row deletion from physical disk space reclamation. MVCC/autovacuum means disk size may not shrink immediately. Avoid expensive exact counts on unbounded tables in normal dashboard refreshes.

Obsidian Storage Management shows policy state (disabled/dry-run/apply), dataset retention settings, last committed runs, estimated bytes and preview candidates, protected data/exclusions, explicit warning about irreversible deletion. No delete button or configuration secrets.

## Implementation and acceptance

1. Validated policy and dataset allowlist.
2. Dependency-aware candidate queries and indexes for checks/metrics/collection runs.
3. Terminal incident/outbox retention, archive/comparison/attempt safety and maintenance audit protection.
4. Transactional bounded executor, dry-run, durable run audit and scheduler.
5. Authenticated read-only API and Obsidian dashboard.
6. Integration tests, migration rehearsal, operator documentation, six CI workflows and merge.

Tests must cover exact UTC cutoff, latest-N preservation, active incidents, cursor evidence, pending/sending leases, archive current/previous references, unevaluated archives, running attempts, cancelled/scheduled/active maintenance, historical suppression, dry-run no mutation, disabled policy, concurrency with writers, audit rollback, batch caps, statement timeout, restart, auth and no secret disclosure. No real production database deletion during development. If a complex category cannot safely satisfy the contract, defer its destructive cleanup and expose the limitation rather than weakening protections.
