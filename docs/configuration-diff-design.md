# Configuration Diff — v1.7

## Contract

Compare authenticated, successfully captured RouterOS configuration snapshots from PR-C. Both archives must have the same inventory device UUID, expected IPv4 address and supported schema version (initially 1). The old capture must finish before or at the start of the new capture; reject reversed, overlapping or identical archive IDs. UUID/IP checks are inventory evidence, not proof of hardware identity. No network request or device write is needed for comparison.

Validate normalized JSON again after AES-GCM authentication and SHA-256 verification. Require exact schema and resource/field sets, scalar types and bounds; reject duplicate JSON object keys, unknown versions and malformed input. Do not silently drop records. Respect the 2 MiB archive limit and bounded row counts.

## Comparison

Canonical unordered row multisets are the source of truth. Cancel equal rows including multiplicity first. Match remaining rows only when a logical key is unique in both original resource sets:

| Resource | Logical key |
|---|---|
| config_interfaces | name |
| config_bridges | name |
| config_bridge_ports | bridge + interface |
| config_bridge_vlans | bridge + normalized vlan_ids tuple |
| config_vlans | name |
| config_ipv4 | interface + address |

Unique matched rows with changed fields count as modified; otherwise unmatched rows count as added or removed. Ambiguous keys must not be arbitrarily paired. Renames, VLAN grouping changes and IPv4 address replacement may appear as additions/removals, not modifications. Categories describe observed differences rather than commands or root cause. The same logical network change may affect more than one resource. Identical content is unchanged even if encrypted bytes differ. Report counts per resource and total; bound detailed output size. Never compare ciphertext or capture timestamps as configuration content.

## Confidentiality

Reuse archive keyring; never expose keys, hashes, row identities, names, old/new values or raw configuration through HTTP, metrics, logs or Telegram. The authenticated API and Obsidian show archive IDs, device UUID, timestamps, status and per-resource change counts only. Counts themselves are infrastructure metadata and require API authentication with no-store. Detailed comparisons available only via trusted operator CLI with explicit private plaintext export using existing POSIX file safeguards. No plaintext on disk unless operator explicitly exports.

## Automatic history

Opt-in disabled-by-default drift evaluation after successful backup, sharing collection leadership and deployment-managed keyring. Compare the immediate preceding successful archive of the same device, not the last successful comparison; if IP or schema changed, record incomparable baseline rather than silently skipping to an older archive. First capture is baseline. Persist one result per newer archive with unique constraint and transactionally bounded processing. Record fixed sanitized failure codes for missing key, invalid archive or incompatible identity; never classify unavailable data as unchanged. Retry transient storage failures, not permanent format failures without explicit operator action. Bound catch-up; do not send historical notification bursts. Configuration history must survive inventory deletion; coordinate future retention with archive references.

Notification design: opt-in generic change-count notification without configuration values, using a dedicated durable outbox and bounded retries; no exactly-once claim. Do not reuse port incident tables. No remediation, restore or automatic configuration changes.

## Delivery sequence

1. Strict normalized snapshot reader and deterministic multiset comparison with unit tests.
2. Archive compatibility checks and trusted CLI comparison/export.
3. Persistent comparison results, Alembic migration and bounded evaluation under scheduler leadership.
4. Authenticated metadata API and Obsidian diff viewer.
5. Optional notification delivery, integration and browser tests, deployment documentation and CI.

## Limitations

Only six observed resource sets from PR-C are covered. Captures are non-atomic and may omit changes between observations; absence of differences does not prove complete device configuration equality. RouterOS field compatibility still requires an authorized lab. No firmware, firewall, VPN, wireless secrets or restore validation is implied.
