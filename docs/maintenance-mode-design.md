# Maintenance Mode — v1.7

## Contract

Maintenance is a bounded, explicitly scheduled notification-suppression window, not a monitoring pause. ICMP/TCP/HTTP checks, collection, backups, configuration comparison, port evaluation, metrics, and incident transitions continue normally. Never change device configuration, service enablement, rule thresholds or network access. No global mute or indefinite window in v1.7. Security/audit events remain outside this feature.

## Window and target identity

Use UTC-aware timestamps and half-open intervals [starts_at, ends_at). At creation require a finite end, start no earlier than server time (allow explicit immediate-start operation), duration at most 7 days, start at most 90 days ahead, bounded printable reason (1–255 characters), explicit target selection. Persist immutable UUID window identity, creation time, original interval, reason, target type (device or group), source group ID/name if applicable, and cancellation time. State is derived from server time: scheduled, active, ended, cancelled. Cancellation is terminal and idempotent; no edit, extension, delete or reopening. Create a new window for a changed schedule. A cancelled active window preserves the historical effective interval until cancellation. No background expiration job needed.

Resolve device targets by immutable inventory UUID. Resolve a group to a fixed snapshot of member UUIDs transactionally at creation, not dynamic membership; reject empty or oversized groups. Cap 256 targets per window. Later additions are not silently muted. Preserve UUID membership history even after inventory deletion; never reassign by IP, hostname or numeric ID. Cap non-ended windows and total retained records with transactionally serialized creation; fail explicitly at limit, no silent eviction. Retention and historical purge belong to PR-G.

## Notification policy

Evaluate a typed device UUID and trusted event timestamp against effective windows; overlapping windows are a union. Suppress both opening and recovery notifications observed during maintenance. Preserve incident status and metrics. Also suppress notification attempts while a window is active at delivery decision time. Suppressed events are terminal, not queued for replay after expiry. Events sent before maintenance cannot be recalled. No synthetic recovery/open notification is generated at the end; an incident that remains open after maintenance remains visible in dashboards and must be reviewed. Document this explicitly rather than promising automatic re-alerting.

Integrate ICMP/device and TCP/HTTP/service notification paths after committed incident transition, using the observed device identity and check timestamp. Revalidate service identity if changed during external check; never infer identity from message content. Add structured suppression decision history with event type, device UUID, event reference/time, decision time and matched window UUID; do not store notification body, credentials or service URL. Use bounded/deduplicated storage, no raw error messages. If maintenance is enabled and policy lookup/storage fails, do not send an unclassified alert; log a sanitized failure and expose operational limitation. Existing behavior unchanged when feature disabled.

For port notification outbox, consult policy using rule.device_uid and incident transition timestamp before enqueue and immediately before dispatch. Persist terminal suppressed status (no lease, no sent_at); update model, migration, API and UI status handling. For configuration drift outbox, consult record.device_uid and archive capture timestamp, not evaluation time, at enqueue and before dispatch. Preserve metadata-only message. Existing pending notifications may be suppressed while a window is active; never postpone them for post-window delivery. A narrow race between final policy check and external HTTP send remains; no exactly-once or strict fencing guarantee. No network I/O in DB transactions. Lock ordering and statement timeouts must avoid cross-worker deadlocks. No new mute of generic Telegram calls without typed context.

## Authorization and operations

Feature off by default. Require enabled API authentication for maintenance endpoints, including reads; shared API key is an administrative credential, not individual identity or RBAC. Do not invent actor attribution. When disabled, mutations rejected and existing windows visible as configured but ineffective. Validate startup configuration. Expose read-only bounded window history, current state, target list and suppression history. POST creates explicit finite window; POST cancellation only; return deterministic errors for invalid target, bounds, stale group or capacity. No arbitrary network commands or secrets accepted. No-store responses. Concurrency-safe creation/cancellation and durable records survive process restarts.

Obsidian Maintenance page: device UUID or group selection, UTC/local timestamp preview, reason, explicit confirmation before scheduling, active/scheduled/history filters, cancellation confirmation, target count and effective interval. Clearly state notification scope and continued monitoring. Show suppression history without message contents. Display maintenance state in relevant incident views where practical, distinguish offline from maintenance, never portray muted as healthy. No automatic changes to production configuration.

## Delivery sequence

1. Model, migration, validated window schemas, transactional repository and boundary tests.
2. Policy and suppression audit, ICMP/service integration and tests.
3. Port and configuration drift outbox integration, terminal state and regression tests.
4. Authenticated API, pagination, validation, concurrency and security tests.
5. Obsidian UI and Playwright coverage.
6. Operator guide, migration rehearsal, all six CI workflows and merge.

Acceptance: test exact start/end and cancellation boundaries, overlaps, UUID changes/IP reuse, group membership snapshot, empty/oversize targets, UTC offsets and naive rejection, restart/expiry, no replay, committed incident history during maintenance, pending outbox suppression and lease cleanup, disabled behavior, authorization, failed policy lookup, and no real Telegram or network access in CI.
