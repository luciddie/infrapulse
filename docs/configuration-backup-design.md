# Configuration Backup (v1.7 design)

## Scope and compatibility

Start with encrypted RouterOS configuration snapshots from fixed HTTPS REST GET resources, not full disaster recovery backups. This deliberately preserves the existing GET-only client boundary. Do not execute arbitrary commands, POST export, create files on routers, import, restore or reboot. MikroTik documents CLI text export limitations and a REST export example that writes a router file; neither full export nor binary backup is promised here.

References:
- https://help.mikrotik.com/docs/spaces/ROS/pages/328155/Configuration+Management
- https://help.mikrotik.com/docs/spaces/ROS/pages/47579162/REST+API
- https://help.mikrotik.com/docs/spaces/ROS/pages/40992852/Backup

## Snapshot content

Versioned explicit resource/field allowlist for static configuration: interfaces (name/type/disabled), bridges, bridge ports, bridge VLAN membership, configured VLAN interfaces and IPv4 addressing. Exclude runtime counters, dynamic addresses, neighbor caches, credentials, scripts, comments and arbitrary fields. Preserve order where meaningful; no claim of an atomic device-wide read. Reject unsupported/malformed responses and incomplete capture rather than treating missing data as deletion. Record format version and capture interval. No firewall, VPN or wireless secrets in initial scope. Actual RouterOS compatibility needs an authorized lab.

## Security and storage

- Explicit per-target opt-in with inventory UUID and expected IPv4, existing TLS verification, local and global network allowlists and dedicated read-only account without sensitive/write privileges.
- Never fall back to insecure TLS or execute operator-provided paths.
- Treat even allowlisted configuration as confidential. Canonical bounded UTF-8 JSON, SHA-256 digest inside an AES-256-GCM encrypted envelope; random 96-bit nonce for each encryption. Bind immutable archive metadata (archive UUID, device UUID, expected IP, schema version, capture timestamps, key ID) as authenticated associated data. Verify tag and digest on retrieval.
- Store ciphertext and nonsecret metadata in PostgreSQL; keys only from deployment-managed secret configuration, never stored in database. Explicit key IDs and old-key retention for key rotation; fail closed on missing key. No plaintext on disk, logs, metrics, errors or API responses.
- Keep capture attempts separate from successful archives; failed captures cannot overwrite a valid archive. Bound total serialized payload and per-device archive count; stop creating new archives at cap rather than silently deleting history. Retention policy is a later feature.
- Metadata-only authenticated API and Obsidian view initially. Decryption/export via trusted operator CLI, not an HTTP endpoint. Never send archive contents through Telegram. Database backups must include ciphertext; separately protect encryption keys.

## Scheduling

Use explicit backup targets, independent intervals (minimum one hour), disabled by default. Share existing collection scheduler leadership; no overlapping local collection/backup operations. Recheck UUID/IP before capture and under inventory row lock at persistence. No transaction held during network I/O. Use durable last-attempt state to bound restart bursts; failures recorded with fixed sanitized codes. Real device polling only after separate authorization.

## Delivery sequence

1. Configuration snapshot resource contract and validation tests.
2. Encryption envelope and keyring tests.
3. PostgreSQL archive/attempt models, migrations, integrity and concurrency tests.
4. Capture service, scheduler integration and secure operator CLI.
5. Metadata API, Obsidian, documentation and CI.

Configuration Diff (PR-D) will compare compatible snapshot format versions only; no automatic remediation. A snapshot is not a restorable full router backup.
