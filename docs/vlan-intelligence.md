# VLAN Intelligence

VLAN Intelligence provides independent read-only RouterOS inventory. It is not a configuration backup or an assertion of forwarding correctness.

## Deployment

Upgrade Alembic to f2a3b4c5d6e7. Enable the [Collection Scheduler](collection-scheduler.md) with API authentication and network policy. In the private collection environment file or deployment Secret, configure:

```dotenv
VLAN_PROFILES_JSON={"enabled":true,"targets":[{"device_uid":"12345678-1234-4234-8234-123456789abc","expected_ip":"192.0.2.1","secret_ref":"INFRAPULSE_VLAN_SECRET_LAB","interval_seconds":900}]}
```

Replace the example UUID and documentation IP with explicitly authorized inventory targets. The named environment variable must contain a valid RouterOsConfig JSON with read-only account credentials, enabled collection, authorized IPv4 networks and trusted TLS settings. Never commit actual credentials. VLAN profiles are disabled by default, accept up to 32 targets and intervals of 60–86400 seconds (default 900). Every enabled secret is validated before dispatch. Restart to apply configuration.

The shared leader rotates at most one VLAN target per 60 seconds globally. Other collection work and target count can delay actual intervals; a 32-target round can exceed 32 minutes. No concurrent local collection is dispatched through the shared collection guard. A durable reservation prevents immediate replays after restart; stale running reservations can be replaced after ten minutes, subject to the configured interval. Identity and dispatch permission are rechecked before publication. This is not a distributed fencing guarantee for in-flight network requests.

## Observation and evidence

Five fixed REST GET projections capture interfaces, bridges, bridge ports, bridge VLAN membership and logical VLAN interfaces. All resources must succeed before publishing. The collector excludes comments, MAC addresses, credentials and client IP data. Maximum 4096 rows per resource, 32768 expanded VLAN evidence units, 2 MiB normalized projection. The latest successful snapshot and latest attempt status are stored per device UUID. Failures retain the previous successful snapshot for the same IP. API suppresses snapshots whose observed IP differs from current inventory. A new reservation for a different IP clears previous evidence; deleting a device cascades to its inventory record.

Configured T/U and current CT/CU are distinct; dynamic and disabled flags can be unknown. Missing fields are not empty membership lists. VLAN IDs are bridge-scoped; matching VID values on different bridges/devices do not prove a common L2 domain. The sparse matrix displays only the current page; an absent cell is not evidence of absence. Bridge CPU membership is labeled explicitly. Captures are non-atomic and may reflect changes during collection.

Diagnostics are advisory. Review explicit overlaps, multiple configured untagged VLANs, PVID membership, unresolved interface/bridge/parent references and ambiguous identities. Filtering-disabled findings are informational. PVID review requires a known active, non-dynamic port, enabled bridge filtering and sufficient membership evidence. Missing optional flags, including disabled on some RouterOS versions, suppress some conclusions. No findings does not prove a correct network. No remediation actions are provided.

## API

All endpoints are GET only, require enabled API authentication and return Cache-Control: no-store on successful responses.

- /api/vlan-inventory: attempted devices, optional device_uid, bounded pagination.
- /api/vlan-inventory/{device_uid}/summary: counts and observation metadata; null counts mean no matching successful observation.
- /api/vlan-inventory/{device_uid}/{section}: domains, memberships, findings, bridges, ports, logical_interfaces, interfaces.

List parameters: limit 1–200, offset 0–1000000. Evidence filters bridge (exact match), vlan_id 1–4094 (PVID for ports). Use bridge filters for bridge-scoped sections; logical interfaces and interfaces are not assigned an inferred bridge. Use VLAN filters for VID-bearing sections. A fixed one-hour threshold labels observations stale independently of the configured collection interval. Latest attempt error does not imply the previous observation is invalid; inspect freshness and timestamps. Running attempts older than ten minutes are marked overdue. No capture is triggered by HTTP.

## Obsidian

Open VLAN Intelligence, choose a device, select the evidence section and filter by bridge/VID. Inspect timestamps, last attempt and freshness before relying on findings. Matrix pages are not full switch diagrams. Use refresh to retrieve another observation. Credentials are not sent to RouterOS by the browser.

## Limitations and rollback

RouterOS only; ORIGO, Cudy and SNMP VLAN support are not implemented. No physical connectivity, ingress filtering, spanning tree or end-to-end traffic validation is claimed. Verify REST field availability on authorized lab hardware before production. All CI collection tests use mocked responses. VLAN inventory is operational metadata in PostgreSQL, separate from encrypted backup archives; protect database access and backups. Downgrading below f2a3b4c5d6e7 deletes VLAN inventory.
