# Changelog

## 2.3.0-rc.12 - Stale-Session UI Refresh & Report Channel Clarification

- **Open-Tab & Overview Revalidation** (`frontend/src/main.tsx`): coalesced `focus` and `visibilitychange` events into a single `revision` refresh, revalidated access when navigating to `Overview`, added monotonic request sequence guards to reject late/out-of-order responses, and cleared cached inventory, metrics, selections, and open inspector state on `401`/`403` or auth loss.
- **Reports Schedule Clarification** (`frontend/src/reports/ReportsCenter.tsx`, `app/api/reports.py`): clarified that scheduled reports save generated archives to Report Generation History in PostgreSQL and that `recipient_channel` is a metadata-only field.
- **Playwright Regression Tests** (`frontend/tests/v230-stale-session-refresh.spec.ts`): added `operator` and `viewer` tests for `A+B -> A -> []`, `global_access -> []`, delayed stale responses, and `403`/`401` clearing.

## 2.3.0-rc.11 - Enforce Site Scope on Report Schedule Creation

- **Site-Scoped Report Schedule Creation** (`app/api/reports.py`): enforced `ensure_site_access(request, db, payload.site_id)` unconditionally in `POST /api/reports/schedules` so site-scoped users cannot create global (`site_id=None`) report schedules (`403 Forbidden`).

## 2.3.0-rc.10 - Fail-Closed Site-Scoped RBAC, Report Filtering & UI Inspector Clearing

- **Explicit `site_scoped` RBAC Mode** (`app/models/auth.py`, `app/security.py`, `app/api/sites.py`, `migrations/versions/t7c8d9e0f1a2_add_user_site_scoped_flag.py`): added `users.site_scoped` (default `true` on migration) so `operator` and `viewer` never receive automatic global access on upgrade or when their last `Site` is revoked (`get_allowed_site_ids()` returns `set()`, i.e. `0` devices), while preserving unrestricted `admin` access and supporting explicit `global_access=true` opt-in.
- **Reports Center & Archive Site Filtering** (`app/services/reports.py`, `app/api/reports.py`): wired `site_id` and `allowed_site_ids` into `build_report()` across `inventory`, `availability`, `sla`, `incidents`, and `changes`, passed `schedule.site_id` in `generate_scheduled_report()`, and enforced `allowed_site_ids` / `ensure_site_access()` on `/api/reports/runs`, `/api/reports/runs/{id}/download`, and schedule endpoints.
- **UI State Reconciliation on Revocation** (`frontend/src/main.tsx`): cleared stale `selected` (`DeviceInspectorDrawer`), `monitorDevice`, `selectedIds`, and `activeSiteId` whenever refreshed inventory/sites no longer include them or return `401`/`403`.
- **Pre-Upgrade Access Audit** (`scripts/audit_user_site_scopes.py`): added non-admin `site_scoped` reconciliation script for `v2.0.2 -> v2.3.0-rc.10` upgrades.

## 2.3.0-rc.9 - Stable Webhook Delivery ID & Configurable Private Lab Targets

- **Stable Delivery Identifier** (`app/services/notification_engine.py`): added `X-InfraPulse-Delivery-ID` header (matching `outbox_uid` in the JSON payload) on webhook deliveries so receivers can deduplicate at-least-once redeliveries after worker crashes.
- **Fail-Closed Private Webhook Opt-In & Scheduler Cleanup** (`app/config.py`, `app/services/operations_scheduler.py`): added `NOTIFICATIONS_ALLOW_PRIVATE_TARGETS` (default `false` for production SSRF protection) wired into `run_due_notification_outbox_once()`, and removed a duplicate function definition.

## 2.3.0-rc.8 - Background Notification Outbox Processing

- **Automatic Notification Outbox Draining** (`app/services/operations_scheduler.py`): added `run_due_notification_outbox_once()` and invoked it inside `OperationsScheduler.tick_once()` under the PostgreSQL advisory lock (`OPERATIONS_SCHEDULER_LOCK_ID`), ensuring queued `notification_outbox` items are automatically delivered, retried with exponential backoff, and transitioned to terminal `sent`/`failed` states without requiring manual `POST /api/notifications/outbox/process` calls.
- **Notification Delivery Regression Coverage** (`tests/test_v230_notifications.py`): added `test_full_event_to_local_mock_webhook_retry_and_crash_before_commit` covering rule evaluation, `OperationsScheduler` outbox delivery to a live local HTTP webhook, `503 -> 200` retry backoff, and at-least-once recovery when a worker crashes before committing after receiver `200`.

## 2.3.0-rc.7 - Multi-Worker Balancing & Long-Checkpoint Resilience

- **Multi-Worker Load Balancing** (`frontend/nginx.conf`): replaced sticky `upstream keepalive` with `proxy_http_version 1.1` and `Connection "close"` (`proxy_connect_timeout 5s`, `proxy_read_timeout 45s/60s`) so requests distribute evenly across all Uvicorn worker processes without head-of-line blocking, restoring `160+ RPS` at 50 concurrent users.
- **Worker Healthcheck & DB Connect Hardening** (`Dockerfile`, `app/database.py`): increased Uvicorn `--timeout-worker-healthcheck` to `60s` and PostgreSQL `connect_timeout` to `15s` to tolerate heavy PostgreSQL checkpoints without false-positive worker kills or `ConnectionTimeout` 500s.

## 2.3.0-rc.6 - Worker Healthcheck, Pool Connect Timeout & Keepalive Rebalancing

- **Uvicorn Worker Healthcheck & DB Connect Timeout** (`Dockerfile`, `app/database.py`): increased Uvicorn `--timeout-worker-healthcheck` from default 5s to `30s` (`UVICORN_WORKER_HEALTHCHECK_TIMEOUT`) to prevent false-positive `SIGKILL` worker restarts under sustained 50-user load, and increased PostgreSQL `connect_timeout` from `3s` to `10s` to survive PostgreSQL checkpoints without `ConnectionTimeout` 500s.
- **Nginx Worker & Keepalive Pool Rebalancing** (`frontend/Dockerfile`, `frontend/nginx.conf`): capped `worker_processes` to `4` (down from 16 `auto`) with `keepalive 16`, `keepalive_timeout 30s`, and `keepalive_requests 500` so total upstream sockets stay bounded (`<= 64`) and rebalance evenly across backend Uvicorn workers.

## 2.3.0-rc.5 - Nginx & Uvicorn Keepalive Alignment

- **Proxy & Upstream Keepalive Alignment** (`frontend/nginx.conf`, `Dockerfile`): added `upstream backend_app` with `resolve`, `keepalive 64`, `keepalive_timeout 60s`, `proxy_http_version 1.1`, and `Connection ""` across API proxy locations, and set Uvicorn `--timeout-keep-alive ${UVICORN_KEEPALIVE_TIMEOUT:-75}` (`75s > 60s`) with aligned `proxy_connect_timeout`/`proxy_send_timeout`/`proxy_read_timeout` to eliminate idle-socket close races and `502` errors under sustained concurrency.
- **Regression Coverage** (`tests/test_v230_rca_engine.py`): added `test_nginx_uvicorn_keepalive_alignment_and_idle_connection` verifying config invariants and live idle HTTP/1.1 connection reuse.

## 2.3.0-rc.4 - Cache RBAC Integrity, Pool Guard & Soak Stability

- **SLA Cache Site/RBAC Integrity** (`app/services/sla_analytics.py`, `app/api/analytics.py`): moved `site_id` and `allowed_site_ids` filtering into SQL inside `compute_sla_analytics()` and included them in `_SLA_CACHE` keys, eliminating in-place mutation of shared cached responses across concurrent users.
- **Cache Bounds & Invalidation** (`app/services/rca_engine.py`, `app/services/advanced_topology.py`, `app/services/sla_analytics.py`): bounded `*_INFLIGHT` lock dictionaries against unbounded query-key growth, reduced TTL to 3.0s for faster cross-worker convergence, and exposed explicit cache invalidators.
- **Crash Observability & Pool Guard** (`Dockerfile`): enabled `PYTHONFAULTHANDLER=1` for native crash diagnostics and aligned `DB_POOL_SIZE`/`DB_MAX_OVERFLOW` sizing for multi-worker PostgreSQL deployments.
- **Regression Coverage** (`tests/test_v230_rca_engine.py`): added tests for SLA cache Site/RBAC isolation without mutation and `NotificationOutbox` recovery after worker crash mid-delivery.

## 2.3.0-rc.3 - Performance Optimization & Soak Readiness

- **RCA & Advanced Topology Optimization** (`app/services/rca_engine.py`, `app/services/advanced_topology.py`): replaced full ORM `Device`/`NetworkInterface` hydration with lightweight column projections, eliminated large `IN (dev_ids)` lists via `JOIN Device` + site filters, passed `now` through `build_layered_topology` to reuse cached RCA evaluations, and added bounded Site/RBAC-isolated TTL caching with single-flight protection against cache-miss stampedes.
- **SLA Analytics Caching** (`app/services/sla_analytics.py`): added bounded 5-second TTL cache with single-flight protection for preset window queries (`24h`/`7d`/`30d`/`90d`) to prevent repeated full `health_checks` aggregations under concurrent load.
- **Scale Verification**: improved 50-user load throughput on 5 Sites / 10,000 devices / 10M `health_checks` from `13.04 RPS, p95=5690.58ms` to `136.05 RPS, p95=607.49ms, p99=869.59ms` with `0` errors.

## 2.3.0-rc.2 - Pre-Release Stabilization & Version Alignment

- **Version Alignment**: aligned `AGENT_VERSION` in `agent/windows_agent.py` with backend, frontend, and Helm chart (`2.3.0-rc.2`).
- **Pre-Release Stabilization**: verified official attested GHCR `v2.3.0-rc.1` deployment, 5-Site / 10,000-device / 10M `health_checks` synthetic environment with overlapping IPs, 10/25/50-user load (`0` errors), Multi-Site RBAC & search isolation, Notification Engine multi-worker `SKIP LOCKED` & restart recovery, Config Management v2 multi-format secret redaction, `v2.2.0-rc.8 -> v2.3.0-rc.1` upgrade & DR (`RTO = 10.86s`), and live browser audit across 6 viewports & 80–200% zoom.

## 2.3.0-rc.1 - Multi-Site, Change Stream, Notification Engine, SDK v2, RCA, Advanced Topology & Config v2

- **Phase 1A — Multi-Site Architecture** (`app/models/site.py`, `app/api/sites.py`, `frontend/src/sites/SitesPage.tsx`, migration `o2d3e4f5a6b7`): `Site` and `UserSiteScope` models, site-scoped RBAC, per-site device identity supporting identical IP addresses across sites, and Sites Overview + Site Switcher UI.
- **Phase 1B — Unified Infrastructure Change Stream** (`app/models/infrastructure_change.py`, `app/services/change_stream.py`, `app/api/changes.py`, `frontend/src/events/ChangeStreamPanel.tsx`, migration `p3e4f5a6b7c8`): unified event stream with topology link appearance/disappearance tracking, flapping detection, and per-device timeline.
- **Phase 2A — Notification Rule Engine** (`app/models/notification_engine.py`, `app/services/notification_engine.py`, `app/api/notifications.py`, `frontend/src/notifications/NotificationRulesPanel.tsx`, migration `q4f5a6b7c8d9`): persistent channels (Telegram, Email/SMTP, Webhook) with `MultiFernet` secrets encryption, SSRF protection, multi-worker `FOR UPDATE SKIP LOCKED` outbox delivery with exponential backoff, deduplication, and visual rule builder.
- **Phase 2B — Integration SDK v2** (`app/integrations/registry.py`, `app/api/integrations_sdk.py`, `docs/INTEGRATION_SDK_V2.md`, migration `r5a6b7c8d9e0`): centralized `ConnectorRegistry` with declarative JSON Schema, contract versioning (`2.0.0`), `ConnectorCircuitBreaker`, `ConnectorRateLimiter`, backward-compatible agent capability negotiation, and dynamic UI form generation.
- **Phase 3A — Root Cause Analysis Engine** (`app/services/rca_engine.py`, `app/api/rca.py`, `frontend/src/diagnostics/RcaPanel.tsx`): site-isolated multi-hop dependency traversal, cycle & redundant-path awareness, Blast Radius calculation, cross-signal correlation with Change Stream / Port Incidents / Config Drift, strict evidence vs limitations & confidence scoring, and Change Stream / Notification Engine integration.
- **Phase 3B — Advanced Network Topology** (`app/services/advanced_topology.py`, `app/api/topology.py`, `frontend/src/topology/LayeredTopologyPanel.tsx`): 5 switchable layers (`sites`, `physical`, `l2`, `l3`, `dependencies`), 6 grouping modes, interactive expand/collapse, zoom/pan, RCA/blast-radius/active-chain overlays, SVG/JSON export, and bounded projection tested up to 10,000 devices.
- **Phase 4A — Configuration Management v2** (`app/models/config_v2.py`, `app/services/config_v2.py`, `app/api/config_v2.py`, `frontend/src/topology/ConfigV2Panel.tsx`, migration `s6b7c8d9e0f1`): MikroTik/ORIGO/Generic config adapters, mandatory secret redaction, SHA-256 deduplication, side-by-side & unified comparison, section filtering, retention policy, and Change Stream / RCA / Notification integration.

## 2.2.0 - Network Operations & Analytics

- **Availability & SLA Analytics** (`app/services/sla_analytics.py`, `app/api/analytics.py`, `frontend/src/monitoring/SlaAnalyticsPanel.tsx`): batched SQL uptime, downtime, MTTR, MTBF, latency, and packet-loss analytics across `24h`, `7d`, `30d`, and custom date ranges with maintenance window exclusion, group summaries, and explicit `ok` / `stale` / `insufficient_data` indicators.
- **Advanced Dashboard** (`app/models/dashboard.py`, `app/api/dashboard.py`, `frontend/src/dashboard/AdvancedDashboard.tsx`, migration `h5c6d7e8f9a0`): customizable Operations & Analytics widget grid on `Overview` (add, remove, reorder, and persist layout per user/actor) with SLA/incident KPIs, 24h performance latency trend, infrastructure health, and agent/integration status.
- **Reports Center** (`app/models/report_schedule.py`, `app/services/reports.py`, `app/api/reports.py`, `frontend/src/reports/ReportsCenter.tsx`, migration `i6d7e8f9a0b1`): inventory, availability, incident history, SLA compliance, and infrastructure changes reports with filtering, preview, CSV/PDF export, and recurring report schedules.
- **Network Diagnostics** (`app/services/network_diagnostics.py`, `app/api/diagnostics.py`, `frontend/src/diagnostics/TopologyDiagnosticsPanel.tsx`): topology-aware outage correlation, observed L2/neighbor dependency mapping, chronological event/diagnostic timeline, and explicit evidence, limitations, and confidence levels.
- **Integration Center** (`app/services/integration_mock.py`, `app/api/integrations_sdk.py`, `frontend/src/integrations/IntegrationCenterPanel.tsx`, migration `j7e8f9a0b1c2`): unified collector schedule management, connection diagnostics, write-only encrypted credential updates, run history, and deterministic RFC 5737 mock mode for MikroTik, ORIGO, and Cudy.
- **RBAC** (`app/models/auth.py`, `app/security.py`, `app/api/users.py`, `frontend/src/auth/UserManagementPanel.tsx`, migration `k8f9a0b1c2d3`): `admin`, `operator`, and read-only `viewer` roles with server-side enforcement, user/role administration, last-admin protection, and authentication/RBAC audit logging.
- **Quality & UX refinement**: unified Obsidian components, responsive navigation and tables, device filters and tabbed inspector with explicit loading/error states, and Connection Map controls.
- **Scheduled reports**: automatic report and integration execution, CSV formula-injection protection, Cyrillic PDF support, and downloadable CSV/PDF archives for newly completed report runs (migrations `l9a0b1c2d3e4` and `m0b1c2d3e4f5`). Existing runs without saved artifacts remain visible and unavailable for download.
- **Integration isolation**: mock observations stay in collection history, mock connections cannot delegate collection to live agents, and live collection rechecks the configured network policy at execution time.
- **Obsidian workspace refinement**: searchable responsive navigation, separate device selection and inspection, facet-consistent export, reworked dashboard and connection map controls, monitoring queues and incident workflows, measured latency and loss charts, report builder and collector management, account/session and agent administration. Missing measurements retain explicit unavailable states. Network agent scan targets require explicit input and authorization is reset when the target changes.
- **Pre-release stabilization (`v2.2.0-rc.4`)**: fixed horizontal overflow in `Diagnostics` (`TopologyDiagnosticsPanel`) on tablet/mobile viewports (`768px`, `390px`, `360px`), added mobile overflow regression coverage, verified 500–10,000 device scale benchmarks, PostgreSQL backup/restore and `g4b5c6d7e8f9` ↔ `m0b1c2d3e4f5` migrations, RBAC/CSRF/allowlist security checks, and updated `docs/UPGRADE_AND_ROLLBACK.md` for `v2.1.0 -> v2.2.0`.
- **Long-term scale & soak readiness (`v2.2.0-rc.5`)**: made `seed_topology_lab_scenario()` idempotent, optimized `compute_monitoring_freshness` with PostgreSQL `LATERAL` index-backward scan (9.2× faster at 10M `health_checks`), added `90d` SLA/timeseries window with SQL bucketing, dropped redundant `health_checks` single-column indexes (migration `n1c2d3e4f5a6`, saving 158 MB per 10M rows), documented Windows Agent upgrade/rollback in `docs/WINDOWS_AGENT.md`, and verified 60-minute continuous soak stability.
- **Scale UX & Operational Verification (`v2.2.0-rc.6`)**: extended `90d` window across Reports Center (`preview`, `export`, schedules) and SLA UI, upgraded Connection Map with `/24` subnet grouping/expansion, device focus, hidden node/link counters, and neighbor chain navigation, added SQL equivalence and retention cleanup regression tests, and verified sustained 10/25/50-user load at 10M `health_checks` with concurrent monitoring writes.
- **Production Readiness & Backend Scaling (`v2.2.0-rc.7`)**: made SQLAlchemy connection pool (`DB_POOL_SIZE=15`, `DB_MAX_OVERFLOW=25`, `DB_POOL_TIMEOUT=10`) and `UVICORN_WORKERS` configurable (`app/config.py`, `app/database.py`, `Dockerfile`), cutting 50-user `p99` latency by 33.7% (and 2-worker RPS +45.3%), verified full clean-host Disaster Recovery (`RTO = 60.72s`), and added full operational documentation (`ADMIN_GUIDE.md`, `OPERATOR_GUIDE.md`, `API_REFERENCE.md`, `HARDWARE_MATRIX.md`, `DISASTER_RECOVERY.md`, `ACCEPTANCE_COSMOS_STAY.md`).
- **Obsidian UI Layout & UX Polish (`v2.2.0-rc.8`, PR #104, PR #105)**: standardized spacing and control tokens (`--space-xs`..`--space-xl`, `--control-h`) in `frontend/src/style.css`, added `.workspace-stack` and responsive `1.35fr / 0.85fr` `.discovery-grid`, eliminated `0px` touching panels and clipped `.panel-head .actions` buttons (such as `Add MikroTik connection`), removed the `540px` cap on `.hotel-import-panel`, compacted `.hero`, `.overview-grid .conn-map-filters`, `.diagnostic-device-bar`, and `.session-row`, unified `Topology` view tabs via `.operator-tabs`, aligned `.operator-kpi` tiles left, improved `#9ca3af` / `opacity: .56` contrast, updated `frontend/DESIGN.md`, and verified all 27 sections across 6 viewports (`1920×1080`–`360×800`), 5 zoom levels (`80%`–`200%`), and `51/51` Playwright tests (`frontend/tests/v220-layout-audit.spec.ts`).

## 2.1.0 - Monitoring & Operations

- **Monitoring Center** (`frontend/src/monitoring/MonitoringPoliciesPanel.tsx`, `app/api/monitoring_policies.py`): full policy CRUD and editing (`PATCH`), device group + explicit ID target selection, priority/interval/timeout controls, 6-state freshness summary & interactive filters (`online`, `offline`, `stale`, `unknown`, `agent_unavailable`, `monitoring_paused`), per-device availability/latency charts, and `ping_batch` execution history.
- **Incident Center** (`frontend/src/incidents/IncidentCenter.tsx`, `app/api/incidents.py`, `app/services/incident_manager.py`, migration `g4b5c6d7e8f9`): incident severity (`critical`/`warning`/`info`), maintenance window suppression, deduplicated lifecycle, operator `acknowledge`/`resolve` workflow with `incident_history` audit trail, L2/subnet outage correlation with confidence & limitations, and mock Telegram delivery verification.
- **Device Intelligence** (`frontend/src/devices/DeviceIntelligenceTools.tsx`, `app/api/devices.py`): `GET /api/devices/{id}/intelligence` separating auto-discovered vs manual provenance, `POST /api/devices/import-csv` preserving manual overrides, bulk selection/updates UI, and tag management.
- **Topology Lab & Connection Map** (`app/services/topology_lab.py`, `docs/TOPOLOGY_LAB.md`, `frontend/src/topology/ConnectionMap.tsx`): isolated RFC 5737 synthetic scenarios (MikroTik RouterOS, ORIGO LLDP/FDB, switch outage, port/IP move, offline agent, stale observations) and Connection Map link details (source, VLAN, stale state, confirmed vs inferred).
- **Scale & Reliability**: verified pagination, search, summary, and freshness performance across 500, 1000, and 5000 synthetic devices (`tests/test_scale_v210.py`), Alembic upgrade/downgrade, and isolated PostgreSQL backup/restore.

## 2.0.2 - Obsidian Grid & UX Polish, Connection Map Path Highlight & Dependency Updates

- **Obsidian Grid System** (`frontend/src/style.css`, `frontend/src/main.tsx`): 5-column responsive Overview KPI strip, 32px engineering background grid, 2-column Settings/Agents/Integrations grids, structured Devices cards with status pills and monospace IPs, 3-column Quick Actions grid, and sticky-header tables.
- **UX Polish** (`PR #74`): compact accessible mobile navigation strip (`<= 650px`) with toggleable full menu, non-blocking `Monitoring Freshness` summary widget on `Overview`, and full upstream/downstream path highlighting on `Connection Map`.
- **Security & Dependency Updates**: updated `cryptography` (`51.0.1`), `ansible-core` (`2.22.1`), `filelock` (`4.6.2`), `actions/checkout` (`v7.0.1`), `actions/setup-python` (`v7.1.0`), and `github/codeql-action/upload-sarif` (`v4.39.7`).
- **Version Alignment**: backend, frontend, Windows Agent (`AGENT_VERSION`), and Helm chart aligned to `2.0.2`.

## 2.0.1 - Interactive Connection Map, Grouped Navigation & Admin VPN Route Allowlist

- **SprutHub-style Interactive Connection Map** (`frontend/src/components/ConnectionMap.tsx`, `frontend/src/pages/Topology.tsx`): interactive force/radial graph showing physical & L2/L3 connections, parent-child links, and status indicators.
- **Grouped Sidebar Navigation & Universalized UI**: collapsed/grouped navigation sections (`Overview`, `Inventory & Topology`, `Monitoring & Automation`, `Integrations`, `Administration`) and generic infrastructure terminology across all deployment profiles.
- **Stale Agent Sync**: automatic offline detection and status synchronization for stale network agents.
- **Explicit Admin VPN Route Allowlist** (`--allow-vpn-interface` / `INFRAPULSE_ALLOWED_VPN_INTERFACES` in `agent/windows_agent.py` and `verify_route_for_cidr` in `app/services/interfaces.py`): fail-closed by default; allows operators to explicitly authorize a named management VPN adapter while still blocking all other virtual/VPN tunnels.
- **Version Alignment**: updated `AGENT_VERSION` (`2.0.1`), backend (`2.0.1`), frontend (`2.0.1`), and Helm chart (`2.0.1`).

## 2.0.0 - Reliable Agent Runtime, Monitoring Scheduler & Integration Engine

### Phase 3: ORIGO, SNMP, LLDP & FDB Collectors
- Read-only `OrigoConnector`, `SnmpSdkConnector`, `LldpSdkConnector`, and `FdbSdkConnector` (`app/integrations/network_collectors.py`) supporting SNMPv2c/v3 and pinned-host-key ORIGO SSH (`ORIGO_READONLY_COMMANDS`).
- Unified Layer-2 switch correlation (`app/services/switch_correlation.py`) matching `fdb_entry` MACs to `devices`, separating multi-MAC uplink/trunk ports from single-MAC access ports, and exposing `GET /api/integration-sdk/l2/latest`.
- `WindowsAgent` (`agent/windows_agent.py`) and `/api/agent-runtime/jobs/{job_uid}/collector-results` support for `origo`, `snmp`, `lldp`, and `fdb` collector jobs.
- Obsidian UI `SwitchCollectorsPanel` (`frontend/src/integrations/SwitchCollectorsPanel.tsx`) inside `Integrations` with FDB, LLDP, Interfaces, VLANs, and PoE tabs, plus `docs/SWITCH_COLLECTORS.md`.

### Phase 2: MikroTik Live Integration
- Read-only `MikroTikConnector` (`app/integrations/mikrotik.py`) for RouterOS v7 via SSH (`paramiko`, host-key fingerprint pinning) and REST API (`httpx`, TLS verification), with fixed read-only command/path allowlists and secret redaction.
- Typed `collector_collect` agent job lifecycle (`agent_jobs.connection_id`, `POST /api/agent-runtime/jobs/{job_uid}/collector-results`), local `credential_ref` resolution in `agent/windows_agent.py` (secrets never leave the agent), and absolute `execution_timeout` enforcement across `/lease-heartbeat` and `ping_batch`.
- `MultiFernet` credential key rotation (`INTEGRATION_ENCRYPTION_PREVIOUS_KEYS`, `rotate_encrypted_credentials`) in `app/services/credentials.py`.
- `correlate_mikrotik_observations` (`app/services/mikrotik_correlation.py`) with MAC-first device matching, `DeviceIpHistory` tracking, manual metadata preservation, `configured` vs `observed` VLAN separation, and segmentation findings (`GET /api/integration-sdk/mikrotik/latest`).
- Obsidian UI `MikroTikPanel` (`frontend/src/integrations/MikroTikPanel.tsx`) inside `Integrations` with connection management, Test Connection, Collect Now, DHCP/ARP/Interfaces/VLAN/Bridge Hosts/HotSpot tables, and segmentation findings, plus `docs/MIKROTIK_COLLECTOR.md`.
- Database migration `f3a4b5c6d7e8` (`down_revision = e2f3a4b5c6d7`).

### Phase 1: Reliable Agent Runtime & Integration Engine

- Reliable Agent Job Lifecycle (`agent_jobs` fields `attempt_count`, `max_attempts`, `execution_timeout`, `lease_expires_at`, `last_progress_at`, `next_retry_at`, `failure_reason`, `policy_id`), `/lease-heartbeat` endpoint, exponential retry backoff, terminal `failed` state, and per-job-type timeouts.
- Automatic Agent Monitoring Scheduler (`monitoring_policies`, `AgentMonitoringScheduler` with PostgreSQL advisory leader lock, maintenance window exclusion, queue backpressure, deduplication, and `GET /api/monitoring-policies/freshness` separating `online`, `offline`, `unknown`, `stale`, `agent_unavailable`, and `monitoring_paused`).
- Universal Integration SDK (`app/integrations/sdk.py`, `integration_connections`, `integration_collection_runs`, Fernet-encrypted credentials).
- Obsidian UI: Monitoring Policies & Data Freshness panels, job attempt/timeout/failure columns in Network Agents, and sidebar word-wrap fix.
- Database migration `e2f3a4b5c6d7` (`down_revision = d1e2f3a4b5c6`).

## 1.9.1 - Authentication & Session Management

- Web UI authentication and PostgreSQL-backed session management (`users`, `user_sessions`, `auth_audit_logs`) with Argon2id password hashing (`argon2-cffi==25.1.0`).
- Atomic initial administrator setup (`POST /api/auth/setup`) requiring `AUTH_BOOTSTRAP_TOKEN` or `X-API-Key` when authentication is enabled, with no hardcoded default password.
- `HttpOnly`, `SameSite=Lax` session cookies (auto-`Secure` behind configured `TRUSTED_PROXIES` or direct HTTPS), `X-CSRF-Token` protection on mutating endpoints including `login`, `logout`, and `setup`, and session rotation on login to prevent session fixation.
- Standard 24-hour sessions and 30-day `Remember me` sessions surviving Backend and Docker restarts, plus active session listing/revocation, password change (revoking other sessions), login rate limiting, account lockout, and audit logging.
- Obsidian UI Initial Setup, Login, sidebar user/logout controls, `Settings -> Account & Security`, preserved active route across session expiration, and backend-unavailable error handling.
- Local administrator recovery CLI (`python -m app.cli.recover_admin`) for password reset, account unlock, and expired session cleanup.
- Full backward compatibility preserved for `X-API-Key`, `X-Agent-Token`, Network Allowlist, and `API_AUTH_ENABLED=true`.
- Database migration `d1e2f3a4b5c6` (`down_revision = c3d4e5f6a7b8`).

## 1.9.0 - Universal Network Operations, Windows Agent & Hotel Profile

- Native Windows Network Agent (`agent/windows_agent.py`) with automatic physical interface selection, VPN/WSL/Docker adapter exclusion, OS route verification, single-instance lock, `lease_token` fencing, segmented `/24` scanning preserving `/20` boundary hosts, `ping_batch` monitoring priority, and `X-Agent-Token` authentication.
- Deployment profiles (`generic`, `office`, `hotel`, `datacenter`, `custom`), `BUILD_SHA` and IEEE OUI database status in `/api/system/info`, `/api/system/oui-status`, and Settings UI.
- Device Intelligence multi-signal classifier (`app/services/device_classifier.py`) supporting 13 categories, OUI vendor enrichment (`POST /api/devices/enrich-vendors`), manual override preservation, and Sber TV evidence evaluation (`Confirmed TV`, `Probable TV`, `Unidentified Device`).
- Hotel Room Mapping (`app/models/hotel.py`, `app/api/hotel.py`) with CSV import and confirmed MAC-based device binding.
- Cudy C200P export import (`import-only`), Network Segmentation Audit (`/api/segmentation/audit`), PostgreSQL-backed `integration_snapshots`, Notifications Center, and Obsidian UI pages.
- Database migrations `a1b2c3d4e5f6`, `b2c3d4e5f6a7`, and `c3d4e5f6a7b8` (`down_revision = f8a9b0c1d2e3`).

## 1.8.0 - Network Intelligence & Diagnostics

- Authenticated passive diagnostics with bounded recorded health, service, incident and topology evidence (#54).
- Explicit, opt-in ICMP and configured TCP probes with target policy, confirmation and bounded execution (#55).
- Deterministic incident hypotheses with evidence references, alternatives and missing evidence (#56).
- Explicit versioned diagnostic snapshots, cursor pagination and read-only retention preview (#57).
- Obsidian Diagnostics workspace with evidence, probe confirmation, correlation and history (#58).
- Network Operations dashboard with recorded inventory/service counts, open incident records and recent snapshot metadata (#59).
- Synchronize application, frontend and Helm versions to 1.8.0.
- Database migration f8a9b0c1d2e3 adds diagnostic_runs. Back up before upgrading; downgrade removes saved diagnostic history.

Active diagnostics is disabled by default. Recorded statuses are not live reachability or historical uptime; hypotheses do not establish root cause. HTTP active probes are not supported. No production deployment or real hardware validation is claimed.

## 1.7.0 - Network Operations & Automation

- Opt-in scheduled collection with PostgreSQL leadership (#46).
- Port incident evaluation and durable notification outbox (#47).
- Encrypted configuration archives and bounded backup attempts (#48).
- Configuration drift comparisons and optional notifications (#49).
- RouterOS VLAN inventory and evidence-based matrix (#50).
- Maintenance windows, notification suppression and audit history (#51).
- Storage Management, bounded retention previews and explicit opt-in Apply for five simple history datasets (#52).
- API, frontend and Helm version synchronization; database migrations through `e7f8a9b0c1d2`.

All new automation is opt-in. Five complex retention categories remain preview-only; no HTTP deletion endpoint exists. Review staging results and verified backups before enabling cleanup. Production deployment, live hardware validation and large-database performance are not claimed.

## 1.6.0 - Network Intelligence & Topology

- PostgreSQL topology observations, interface inventory and collection history (#39).
- Opt-in SNMPv3 authPriv discovery with bounded read-only IF-MIB collection (#40).
- LLDP observations, conservative neighbor resolution and evidence-based graph projection (#41).
- Optional verified-HTTPS RouterOS REST adapter for interface, bridge, VLAN and neighbor snapshots (#42).
- Interactive Obsidian topology and interface inspector (#43).
- Historical port samples, optional traffic counters, interval rates, observed transitions and port dashboard (#44).
- Alembic revisions `e5f6a7b8c9d0` and `f6a7b8c9d0e1`; back up before upgrading. Downgrading deletes new observation history.
- Synchronize application, frontend and Helm versions to 1.6.0.

Collectors require explicit authorized targets. No automatic port polling, port alerts, retention policy or live hardware validation is claimed. Rates are interval estimates; topology is observed evidence, not proof of physical cabling.

## 1.5.0 - Device Identity and Network Intelligence

- Stable device UUIDs, conservative MAC matching, IP history and IP conflict observations (#35).
- Groups, tags, site-aware inventory, reports and confirmed bulk asset updates (#35).
- Transactional discovery and monitoring events, filtered timeline API and regression tests (#36).
- Obsidian Events, Conflicts and Assets views, per-device network history, group creation and bulk operations; browser regression tests (#37).
- Database migrations `c3b4d5e6f7a8` and `d4e5f6a7b8c9`; back up before upgrade. No historical event backfill or automatic port-change detection.
- Synchronize application, frontend and Helm versions to 1.5.0.

## 1.4.0 - Security and Reliability Hardening

- Enforce fail-closed API authentication in `ENVIRONMENT=production`, add configurable sliding-window rate limiting (`/api/*`), TLS-capable Helm Ingress, and parameterize Ansible security & Grafana admin password configuration.
- Prevent stale `DeviceEditor` `PATCH` responses/updates via `AbortController` on device/key switch or unmount, remove unused `Database` import, and add Playwright regression test.
- Align `id` and `scan_id` fields across scan history and live/completed scan result endpoints, include `device_id` in completed scan results, and add `SECURITY.md`, `docs/threat-model.md`, and `docs/audit-design.md`.

## 1.3.1

- Fix duplicate React keys in `DeviceEditor` and `DeviceAuditHistory` inside the Device Inspector (#28).
- Update backend, frontend, and Helm chart versions to `1.3.1` (#29).

## 1.3.0 - Infrastructure Management

- Server-side inventory search, filtering, sorting, and pagination.
- Device metadata editor and per-device change history (`device_audit`).
- Saved network profiles (`network_profiles`) with explicit scan authorization.
- Filtered CSV/JSON export, global status totals, and read-only monitoring configuration.

## 1.2.0 - Obsidian Reliability and UX

- Preserve submitted scan state across navigation, select a server interface and retry unavailable status.
- Bound API requests with timeouts; require explicit acknowledgement of uncertain scan outcomes.
- Filter and sort loaded inventory, with client-side pagination and explicit subset limits.
- Extended device inspector and links to recorded health checks.
- Completed scan results, recorded check latency charts and incident status filters.
- Responsive layout refinements and expanded Playwright regression suite.


## 1.1.0 - Obsidian

- React and TypeScript workspace with seven sections, responsive inventory and authorized discovery.
- Optional loopback Docker Compose UI and opt-in Helm deployment.
- Same-origin Nginx API proxy, in-memory API key and read-only non-root runtime.
- Browser tests, isolated container smoke tests and Trivy vulnerability gate.
- Patched Nginx 1.30.8 runtime and removal of unused modules.
- Commit-addressed frontend container publication from the tested image.
- Live lab screenshots and setup documentation.

## 1.0.0

- Optional API key authentication for REST API routes.
- IPv4 network allowlist for discovery and scheduled/manual probes.
- Configuration validation, security-denial logging and CLI option fixes.
- Protected Compose integration test and Helm security schema validation.
- Portfolio README, architecture, delivery and demonstration documentation.

## Earlier development milestones

- Network discovery, PostgreSQL inventory, scan history and REST API.
- ICMP/TCP/HTTP monitoring, analytics, incidents and Telegram notifications.
- Prometheus, Grafana, Alertmanager and non-root container image.
- CI/CD with image identity checks, Trivy, SPDX SBOM and provenance.
- Digest-pinned Compose deployment, backup and conservative rollback.
- Ansible configuration management and Terraform isolated resources.
- Kind/Helm staged deployment, persistent storage and resilience tests.

These are development milestones, not previously tagged releases.
