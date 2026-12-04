# Network Intelligence & Topology (v1.6 design)

Status: original v1.6 design, with PRs A–F implemented in main. See [port monitoring](port-monitoring.md) for the actual implementation and limits. The architecture diagram and acceptance criteria below describe design intent, not a deployment claim.
Baseline: v1.5.0. Preserve existing discovery, monitoring, device identity,
asset metadata and event history.

## Architecture

```mermaid
flowchart LR
    Operator --> API[Authenticated topology API]
    API --> Policy[Target policy and explicit collection profile]
    Policy --> Collector[Bounded read-only collectors]
    Collector --> SNMP[SNMP system IF-MIB LLDP-MIB]
    Collector --> ROS[Optional RouterOS read-only adapter]
    SNMP --> Normalizer
    ROS --> Normalizer
    Normalizer --> DB[(PostgreSQL observations)]
    DB --> Graph[Evidence-based topology projection]
    Graph --> API
    API --> UI[Obsidian topology and port inspector]
```

Collectors must not update operator-managed metadata or overwrite v1.5
device identity. Existing integer device IDs and UUIDs remain anchors.
The current illustrative inventory canvas is not a physical network map.

## Data model proposal

- network_interfaces: device foreign key, collector/interface identifier,
  name, description, MAC, administrative and operational status, speed,
  observation timestamps. Unique per device and collector identifier.
  SNMP ifIndex can change after reboot; it is not immutable hardware identity.
- neighbor_observations: reporting device and local interface, protocol,
  remote chassis/port IDs, advertised system name and management address,
  optional resolved remote device, first/last observation, expiry.
  Preserve unmatched or ambiguous neighbors; do not silently create devices.
- collection_runs: device, collector, start/end timestamps, bounded outcome
  (success/partial/error), sanitized error classification.
- topology projection: link evidence and freshness, derived from observations.
  Distinguish one-sided LLDP observations, corroborated observations and stale
  links. No inferred physical links from matching subnet, ping or vendor alone.
- Port change events are a later extension: compare complete observations;
  failed collection does not imply link down. Separate observed status from
  incident threshold and avoid duplicate events for unchanged samples.

All schema changes require Alembic migration, database tests and rollback
documentation. Credential values are not stored in these observation tables.

## Collection and security

- Disabled by default, explicit known-device targets only, no automatic
  probing of neighbors. Reuse existing network policy and require a configured
  allowlist for new collectors even in demo mode.
- SNMPv3 authPriv preferred. Initial SNMPv2c support, if implemented, is
  opt-in and restricted to an isolated trusted management network. Read-only
  accounts, no default community guessing or SNMP SET.
- RouterOS integration is optional, uses a dedicated least-privilege
  read-only account, verified TLS for supported API transport, no arbitrary
  command endpoint. Do not change VLAN, firewall or interface settings.
- Credentials supplied through deployment-managed secrets, never returned
  by REST, committed to Git, included in logs or exposed to the UI.
- Limit concurrent requests, walk rows, per-target deadline and response size.
  Never follow advertised management URLs or addresses automatically.
- Treat device names and LLDP fields as untrusted text. Render safely.
- Keep network I/O outside database write transactions. Recheck target identity
  before persisting, and distinguish failed/partial runs from successful
  empty results. Keep stale data labeled instead of deleting on errors.
- No production probes or hotel credentials in CI; use synthetic fixtures
  and isolated protocol simulators. Dependencies must be reviewed and pinned.

## Delivery sequence

1. PR-A: topology schema, observation repository and read-only API,
   migrations, fixture-driven tests. No network collector enabled.
2. PR-B: SNMP transport and system/interface collection, explicit opt-in,
   timeout and policy tests, isolated integration tests.
3. PR-C: LLDP neighbor normalization, conservative resolution and graph
   projection, ambiguity and stale observation tests.
4. PR-D: optional RouterOS adapter, read-only verified transport,
   fixture tests and explicit operator configuration.
5. PR-E: Obsidian topology, interface inspector, freshness and error states,
   Playwright and mobile layout tests.
6. PR-F: port transition history and bounded monitoring, security review,
   migration/rollback rehearsal, release documentation and CI.

Configuration backups are deferred until credential management, transport
verification, encryption and retention have been designed separately.
No automated remediation or configuration writes in v1.6 initial scope.

## Acceptance criteria

- Existing v1.5 API and monitoring tests remain green.
- Duplicate observations do not produce duplicate links.
- Ambiguous identity remains unresolved; stale or failed collection is visible.
- Unauthorized and out-of-policy requests perform no network I/O.
- Secrets never appear in API payloads, logs or fixtures.
- UI clearly identifies observed evidence and does not invent network links.
- Docker, Kubernetes and security workflows pass before release.
