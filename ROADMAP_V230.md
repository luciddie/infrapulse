# InfraPulse v2.3.0 Roadmap & Stabilization Status

## Completed Phases (PRs #107–#114)
- **Phase 1A — Multi-Site Architecture**: `Site`, `UserSiteScope`, site-scoped RBAC, per-site IP uniqueness, Site Switcher & Sites Overview.
- **Phase 1B — Unified Infrastructure Change Stream**: `InfrastructureChange`, link delta detection, flapping detector, Change Stream UI.
- **Phase 2A — Notification Rule Engine**: `NotificationChannel`, `NotificationRule`, `NotificationOutbox`, `NotificationDeliveryHistory`, `SKIP LOCKED` delivery worker, SSRF & `MultiFernet` protection.
- **Phase 2B — Integration SDK v2**: `ConnectorRegistry`, declarative JSON Schema, `ConnectorCircuitBreaker`, `ConnectorRateLimiter`, agent capability negotiation.
- **Phase 3A — Root Cause Analysis Engine**: multi-hop site-isolated traversal, cycle/redundancy handling, Blast Radius, cross-signal correlation, `RcaPanel`.
- **Phase 3B — Advanced Network Topology**: 5 layers, 6 groupings, 10k-device bounded projection, RCA overlays, SVG/JSON export.
- **Phase 4A — Configuration Management v2**: MikroTik/ORIGO/Generic adapters, secret redaction, SHA-256 deduplication, side-by-side & unified diff, retention.
- **Phase 4B — Stabilization (`v2.3.0-rc.1`)**: cross-subsystem integration, 10k-device multi-site scale tests, 6-viewport & 80–200% zoom visual audit, isolated RC1 deployment.

## Known Pre-Stable Limitations (Before v2.3.0 GA)
1. Live hardware acceptance on MikroTik CCR2004, ORIGO OS3152, Cudy AP1300, and Yeastar/Fanvil endpoints is deferred until physical lab access is available (all Phase 1–4 verifications used RFC 5737 synthetic fixtures and mock collectors).
2. Automated live `health_checks` 10M-row soak test was validated in `v2.2.0-rc.5`/`rc.6`; `v2.3.0-rc.1` verified 10,000-device multi-site topology projection and RCA traversal latency.
3. Helm chart / Kubernetes manifests should be upgraded with `--upgrade` and `alembic upgrade head` (`s6b7c8d9e0f1`).
