# Port Alerting (v1.7 design)

## Scope
Opt-in incident evaluation for explicitly selected monitored interfaces. Consume committed interface samples; never probe or change equipment from the alert evaluator. Keep device/service incidents independent.

## Evidence and policy
- Bind each rule to interface identity (device UUID, collector, interface key, expected name/MAC). Never apply a rule to a replacement port automatically.
- Link-down: two consecutive admin-up/oper-down samples within a bounded gap, with an observed up baseline before opening. Link-up recovery: two consecutive admin-up/oper-up samples. Unknown/admin-down breaks evidence; missing observations never open or resolve an incident.
- Flapping: at least four observed transitions in a ten-minute window; recovery requires fresh continuous observations below the configured threshold. No inference of unobserved transitions.
- Utilization: threshold 85%, recovery below 70%, three valid adjacent intervals each. Use max of available directions only for opening; require both directions for recovery. Reject implausible utilization above 100% as invalid evidence. Require known stable speed.
- Error/discard rates: opt-in explicit per-rule thresholds, hysteresis, valid intervals only; missing counters are unknown, not zero. Estimated counter intervals require explicit operator opt-in.
- Bounds and thresholds are initial defaults, not universal SLAs. No default alerts on every discovered access port.

## Persistence and notifications
- Persist per-rule evaluation cursor and open/resolved incidents transactionally. A unique partial index prevents duplicate open incidents. Serialize evaluation under rule row lock. Ignore duplicate/out-of-order samples; do not skip unknown observations when counting streaks.
- Record observed sample timestamps, not inferred physical outage start. Preserve incident history when a rule is disabled. A changed identity suspends evaluation.
- Evaluate after committed collection, in a separate transaction: failures in alerting must not invalidate network observations. A bounded catch-up mechanism should handle interruption without sending a burst of historical notifications.
- Telegram is optional, after commit, on transitions only. Prefer a persistent outbox with bounded retries; delivery is at-least-once, not exactly-once. Never include credentials in notifications.
- Authenticated read-only API and Obsidian incident view. Rules initially deployment-managed; no unauthenticated configuration or trigger.

## Delivery sequence
1. Pure evidence evaluation and unit tests.
2. Rule/state/incident persistence, migration and concurrency tests.
3. Scheduled evaluation and deduplication.
4. Notification delivery and retry behavior.
5. Read-only REST API, Obsidian and operational documentation.
6. CI, migration rollback validation and merge.

Live hardware and Telegram delivery require separate authorized lab verification.
