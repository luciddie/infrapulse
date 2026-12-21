# InfraPulse v2.0.0 Architecture — Phase 1

## 1. Reliable Agent Runtime (`agent_jobs`)

InfraPulse v2.0.0 replaces fixed 600-second leases with bounded, type-aware job execution:

- **Per-type execution timeouts**: `ping_batch` (`45s`), `arp_refresh` (`90s`), `scan_cidr` (`300s`), `scan_segmented` (`900s`).
- **Lease & Fencing**: Each claim increments `attempt_count`, generates a fresh `lease_token`, and sets `lease_expires_at`. Progress updates and `POST /api/agent-runtime/jobs/{job_uid}/lease-heartbeat` extend the lease; stale `lease_token` submissions receive `409 Conflict`.
- **Bounded Retries & Exponential Backoff**: `recover_expired_jobs` re-queues expired jobs with `next_retry_at = now + min(300, 10 * 2**(attempt_count - 1))` and `failure_reason = "lease_expired"` or `"execution_timeout"`. Once `attempt_count >= max_attempts`, the job transitions to terminal `failed` (`failure_reason = "max_attempts_exceeded"`).
- **Backward Compatibility**: Older v1.9.x agents that do not call `/lease-heartbeat` remain supported via `lease_expires_at` and `execution_timeout` recovery.

## 2. Automatic Agent Monitoring Scheduler (`monitoring_policies`)

- **Leader Election**: `AgentMonitoringScheduler` uses PostgreSQL `pg_try_advisory_lock(918273999)` so multiple backend workers/replicas never schedule duplicate ticks.
- **Policy Evaluation**: Evaluates enabled, unpaused `MonitoringPolicy` records (`interval_seconds`, `priority`, `device_ids`, `device_group_id`, `max_concurrent_jobs`, `timeout_seconds`), excludes devices in active `MaintenanceWindow`s, enforces queue backpressure and per-target `ping_batch` deduplication.
- **Agent-Aware Freshness**: `GET /api/monitoring-policies/freshness` separates `online`, `offline`, `unknown`, `stale`, `agent_unavailable`, and `monitoring_paused`. An offline agent never marks devices offline.

## 3. Universal Integration SDK (`app/integrations/sdk.py`)

- **Connector Contract**: `IntegrationConnector` (`validate_connection`, `discover_capabilities`, `collect_readonly`) producing `NormalizedObservation` records with `source_vendor`, `source_host`, `observed_at`, and `provenance`.
- **Credential Protection**: Credentials are encrypted at rest via Fernet / `MultiFernet` (`app/services/credentials.py`, supporting `INTEGRATION_ENCRYPTION_PREVIOUS_KEYS` rotation via `rotate_encrypted_credentials`), never returned by `/api/integration-sdk/*` endpoints, and decrypted only inside authorized collection runs.
- **Collection History & Freshness**: Every run is recorded in `integration_collection_runs` with `observations_count`, `observations_json`, and `structured_error`.

## 4. MikroTik Read-Only Collector (`app/integrations/mikrotik.py`)

- **Strict Read-Only Contract**: `MikroTikConnector` collects RouterOS v7 state using a fixed allowlist of read-only SSH commands (`ROUTEROS_READONLY_SECTIONS`) and REST API `GET` paths (`is_safe_rest_path`). Arbitrary commands and mutating RouterOS operations are rejected by `is_safe_readonly_command`.
- **Transport & Verification**: Supports RouterOS v7 REST API (`httpx` with TLS verification and optional `ca_cert_pem`) and SSH (`paramiko` with `_PinnedHostKeyPolicy` verifying `ssh_host_fingerprint` SHA-256 or known-hosts). Credentials and secret values are scrubbed from logs/errors via `redact_secrets`.
- **Typed Agent Delegation**: When `agent_id` is set on a connection, `POST /api/integration-sdk/connections/{id}/collect` enqueues a typed `collector_collect` job (`agent_jobs.connection_id`). On claim, `WindowsAgent` receives only `collector_spec` (no secrets), resolves `credential_ref` locally (`load_local_credentials`), executes the allowlisted collector within `execution_timeout` with lease heartbeats, and submits results to `POST /api/agent-runtime/jobs/{job_uid}/collector-results`.
- **Device Correlation & Segmentation**: `correlate_mikrotik_observations` (`app/services/mikrotik_correlation.py`) correlates DHCP leases, ARP, interfaces, bridge hosts, VLANs, and HotSpot hosts against `devices` (MAC-first matching, recording `DeviceIpHistory` on IP changes without overwriting manual metadata) and stores normalized `configured` vs `observed` VLAN and segmentation findings in `IntegrationSnapshot("mikrotik_latest")`.

## 5. ORIGO, SNMP, LLDP & FDB Switch Collectors (`app/integrations/network_collectors.py`)

- **Connectors**: `OrigoConnector`, `SnmpSdkConnector`, `LldpSdkConnector`, and `FdbSdkConnector` implement `IntegrationConnector` using bounded read-only SNMPv2c/v3 (`SnmpWalkClient`) and pinned-host-key SSH (`ORIGO_READONLY_COMMANDS`).
- **L2 Correlation (`app/services/switch_correlation.py`)**: `correlate_switch_observations` matches `fdb_entry` MACs to `devices`, separates multi-MAC uplink/trunk ports from single-MAC access ports, and persists `IntegrationSnapshot("l2_latest")` exposed via `GET /api/integration-sdk/l2/latest`.
