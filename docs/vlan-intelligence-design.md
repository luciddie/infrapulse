# VLAN Intelligence — v1.7

## Scope and trust boundary

Collect independent, explicitly authorized RouterOS VLAN observations with the existing HTTPS REST client, target allowlist, inventory UUID/IP revalidation and shared collection leadership/guard. No device writes, active traffic probes, arbitrary commands or credential disclosure. Do not decrypt configuration backups in HTTP handlers or repurpose encrypted snapshot contents as public inventory. VLAN inventory is a separate opt-in operational dataset; authenticated API access is mandatory. Store only the explicitly selected VLAN evidence, not addresses of clients, credentials, comments or full configurations.

Initially support RouterOS only. No claim of SNMP Q-BRIDGE-MIB, ORIGO or Cudy coverage until separately implemented and verified.

## Evidence model

Read interfaces, bridges, bridge ports, bridge VLAN membership and VLAN interfaces via fixed allowlisted REST resources. Add dedicated resource projections if required to distinguish missing fields from empty lists and configured membership from current membership. Keep dynamic flags, disabled state, bridge VLAN filtering, port PVID, configured tagged/untagged and current tagged/untagged evidence distinct. Unknown or absent required evidence must not be interpreted as false or empty. Preserve bridge CPU membership and unresolved interface names. Do not flatten multiple bridges into a single broadcast domain.

Validate VLAN IDs in 1..4094, ranges, bounded printable names, boolean fields, row counts and total expanded membership before allocation. Reject malformed or oversize observations without publishing partial inventory. A collection is non-atomic across REST requests. Preserve last successful observation when a collection fails; expose freshness, latest attempt outcome and explicit stale/unknown status.

## Persistence and scheduling

Use a versioned per-device observation, associated with immutable inventory device UUID, expected IP and timestamps. Replace the latest successful projection in a transaction after revalidating identity; retain bounded attempt status. Do not publish observations under a reassigned IP or deleted/replaced inventory identity. Separate VLAN profiles and secrets or explicit reuse of authorized collection credentials; disabled by default, bounded target count and interval, no overlapping network calls. Reuse shared scheduler leadership; no database transaction during network I/O. Establish caps on expanded membership, observations, API page size and report generation before adding historical retention.

## Diagnostics

Emit deterministic evidence-backed advisory findings, not automated fixes:

- Explicit tagged and untagged overlap for the same bridge, VID and interface.
- Multiple distinct configured untagged VLANs on a port: review, not proof of failure.
- Configured PVID absent from observed static/current untagged membership: review only with sufficient evidence; implicit/dynamic membership may explain the result.
- Unknown bridge or interface references: unresolved evidence, not proof of a missing physical port.
- Bridge VLAN filtering disabled: informational; do not call configured entries effective forwarding policy.
- VLAN interface parent references and bridge CPU membership: present evidence, flag unresolved references without inferring packet reachability.

Suppress conclusions requiring missing evidence; distinguish disabled/inactive ports and disabled bridges. No generic access/trunk assignment solely from PVID or number of VLANs. Compare VLAN membership across devices only as an inventory of matching numeric IDs; the same VID does not establish a shared L2 domain. LLDP associations may be shown separately with timestamps and confidence; no inferred end-to-end forwarding guarantee.

## API and Obsidian

Read-only authenticated endpoints for device observation metadata, VLAN inventory, membership and findings with bounded pagination and filters by device, bridge and VLAN ID. Cache-Control: no-store. Never return credentials, encrypted archives or raw RouterOS responses. Expose configured and current membership separately, timestamps, freshness, collection coverage and diagnostic limitations. No unfiltered cross-device topology projection above a documented bound.

Obsidian VLAN Intelligence: summary counts, device/bridge/VID filters, membership matrix, PVID, VLAN filtering, VLAN interface parents, advisory findings and stale/no-data/error states. A matrix cell indicates observed membership, not verified reachability. Existing topology links remain independent evidence. No remediation buttons.

## Delivery sequence

1. Strict VLAN evidence reader, bounded expansion and deterministic diagnostics, fixture tests.
2. Persistence model, migration and transactional repository.
3. Opt-in collection profiles, scheduler integration, failure/freshness handling.
4. Authenticated read-only API and security/integration tests.
5. Obsidian VLAN inventory and membership viewer with browser tests.
6. Operator documentation and all six CI workflows before merge.

## Acceptance

Test VLAN ranges and duplicates, multiple bridges, CPU membership, static/dynamic and current/configured distinctions, unknown/missing evidence, disabled filtering, stale data and failed capture preservation, target identity changes, expansion limits, API auth and pagination. Mock all network I/O in CI. Validate real RouterOS field behavior in an authorized lab before production; no claim of operational VLAN correctness based on these fixtures.
