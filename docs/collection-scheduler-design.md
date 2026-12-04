# Collection Scheduler (v1.7 proposal)

## Scope

Extend the v1.6 explicit SNMPv3 and RouterOS entry points with opt-in periodic collection. Keep the existing ICMP/TCP/HTTP MonitoringScheduler independent. No automatic discovery of targets, configuration writes or credential exposure.

## Proposed policy

- Disabled by default. Explicit deployment-managed target profiles only.
- Each profile binds device UUID, expected IPv4 address, collector and secret reference. Revalidate identity and authorization before every collection and again before persistence. Reject changed addresses rather than automatically retargeting.
- Credentials are deployment-managed secrets, not database or browser settings. Validate configuration without exposing values in logs or API.
- Single sequential worker initially, bounded target count, per-target deadlines, monotonic scheduling and no overlapping cycles. Reuse collector single-flight guard; busy outcomes defer rather than retry in a tight loop.
- PostgreSQL advisory lock for scheduler leadership across processes, with lock ownership tied to a dedicated connection; abort further dispatch on lost leadership. Document connection-loss race and single-worker deployment requirement until fencing is implemented.
- Shutdown stops dispatching new work; in-flight bounded collectors finish before exit. No database write transaction spans network I/O.
- Record sanitized outcomes, last success and next due time. Failed collection never means link down.
- Read-only authenticated status API; no public trigger or secret fields.
- Retention, port alerts and configuration backup are separate follow-up work.

## Delivery sequence

1. Validated immutable target profiles and secret-loading boundary.
2. Identity-bound collection entry points and scheduler lifecycle.
3. Leadership and bounded dispatch tests, including shutdown and policy denial.
4. Authenticated status and operational metrics.
5. Deployment configuration, documentation and isolated CI.

## Acceptance

No packets when disabled or configuration invalid. No collection of an unlisted target. Identity changes reject dispatch. No overlapping local cycles. No secret values in status/logs. Mocked tests cover failures and recovery; live equipment validation is separate.
