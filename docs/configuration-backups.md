# Configuration backups

Configuration backups are opt-in, read-only RouterOS REST snapshots, not RouterOS binary backups or complete restorable exports. The six selected resource sets are interfaces, bridges, bridge ports, bridge VLAN membership, VLAN interfaces and static IPv4 addresses. Dynamic entries are excluded where the API exposes their dynamic flag. Unsupported or malformed required fields abort capture. A snapshot is not atomic across resources. No actual router changes, restores or arbitrary commands are supported.

## Deployment

Upgrade the database to Alembic head before starting the application. Enable the existing Collection Scheduler with API authentication and global network policy (see collection-scheduler.md). Use one replica. Supply the following in a private collection environment file (Compose overlay) or the existing collection Secret (Helm). These are illustrative values for an authorized lab only; substitute real inventory identity and approved addresses.

```dotenv
BACKUP_PROFILES_JSON={"enabled":true,"targets":[{"device_uid":"12345678-1234-4234-8234-123456789abc","expected_ip":"192.0.2.10","secret_ref":"INFRAPULSE_BACKUP_SECRET_LAB","interval_seconds":86400}]}
INFRAPULSE_BACKUP_SECRET_LAB={"enabled":true,"allowed_networks":["192.0.2.10/32"],"username":"REPLACE","password":"REPLACE"}
BACKUP_KEYRING_JSON={"active_key_id":"key-1","keys":{"key-1":"REPLACE_WITH_RANDOM_32_BYTE_BASE64_KEY"}}
```

Generate each key using a cryptographically secure random generator (32 bytes, standard Base64). Store the keyring in the deployment secret manager; do not commit, print or transmit it in support logs. Never reuse a key ID for different material. Retain all required old keys separately from database backups; losing a key makes its archives unrecoverable. Rotate by adding a new key and setting active_key_id to it, then restart. Old archives are not reencrypted automatically. Use a dedicated read-only RouterOS account without write or sensitive privileges, a trusted TLS certificate (IP SAN), and a mounted CA bundle if necessary. No TLS bypass is supported.

## Scheduling and storage

Default interval 24 hours, minimum one hour, maximum 30 days. Maximum 32 explicitly configured targets. Sequential round-robin checks at a minimum 60-second delay between target checks, sharing collection leadership and network guard. Long collection or alert jobs can delay capture. The last durable attempt, including failures, determines when the next is due. A stale running attempt is marked interrupted when its target is next examined after ten minutes. Leadership loss cannot cancel an already in-flight network read; no archive is intentionally persisted after detected loss. UUID and IP are checked before capture and at persistence, not proof of physical device identity.

Archives use AES-256-GCM and SHA-256 inside ciphertext. Metadata is authenticated as associated data. Maximum snapshot 2 MiB, 128 archives and 4096 attempts per device; limits stop new reservations without deleting history. These are per-device application limits, not a global disk quota. Failed capture never replaces an existing archive. Device removal does not delete history. No automatic retention or deduplication of unchanged content yet. Database access and disk usage still require monitoring.

## Operator commands

Run in a trusted environment with the correct database and migrated schema. Metadata listing needs database access, verification and export also require the original keyring.

```bash
python -m app.backup_cli list --limit 50
python -m app.backup_cli attempts --device-uid 12345678-1234-4234-8234-123456789abc
python -m app.backup_cli verify ARCHIVE_UUID
mkdir -m 700 private
python -m app.backup_cli export ARCHIVE_UUID --output private/snapshot.json --allow-plaintext
```

Replace ARCHIVE_UUID with an actual archive UUID. Export is POSIX-only and creates a new 0600 plaintext file in an operator-owned private directory; use a trusted encrypted filesystem, not a shared mount. A crash may leave an incomplete file. Protect and remove exported copies according to local policy. No configuration is printed to stdout.

## API and Obsidian

GET /api/configuration-backups/archives, /attempts, /summary and /archives/{archive_uid} under that prefix. Authentication must be enabled even in development. Responses contain metadata only, never key IDs, key material, ciphertext or plaintext. Device UUID filters apply to all lists and summary; outcome filter applies to attempts. Obsidian Configuration Backups shows these records, not live verification. No HTTP capture, decrypt, delete or restore endpoint.

## Migration and validation

Revision c9d0e1f2a3b4 introduces the archive and attempt tables. Downgrading below it destroys both histories. Back up the database and preserve keys separately. CI exercises migrations against disposable PostgreSQL, fake RouterOS captures, cryptographic tamper tests, API security and mocked browser requests. Real RouterOS field compatibility and production recovery must be verified separately before operational use.

## Configuration change detection

See [Configuration Diff](configuration-diff.md) for authenticated archive comparison, automatic drift history and optional change-count notifications.
