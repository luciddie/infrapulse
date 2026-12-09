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
- **Credential Protection**: Credentials are encrypted at rest via Fernet (`app/services/credentials.py`), never returned by `/api/integration-sdk/*` endpoints, and decrypted only inside authorized collection runs.
- **Collection History & Freshness**: Every run is recorded in `integration_collection_runs` with `observations_count`, `observations_json`, and `structured_error`.
