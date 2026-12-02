# Infrastructure management

## Inventory API

GET /api/devices supports limit (1–500), offset, q (literal case-insensitive
substring), status (online/offline/unknown), sort (id/ip/hostname/vendor/last_seen/status),
and direction (asc/desc). Total reflects the filters. PostgreSQL sorts IPs numerically.
GET /api/devices/summary reports global status counts.

PATCH /api/devices/{id} updates only display_name, category, location, floor,
zone, asset_tag and notes. Omitted fields are unchanged; null or whitespace
clears a field. Discovery continues to own IP, MAC, hostname, vendor and status.
Inventory identity is still IP-based, not a durable physical asset identity.

GET /api/devices/{id}/audit returns paginated metadata changes, newest first.
Updates and audit inserts commit together. The log does not identify individual
operators, is not tamper-proof, and is deleted if its device is deleted.

GET /api/devices/export?format=csv or format=json exports all matching rows
(up to 10,000); q and status are optional. Larger exports return 413. CSV
has a UTF-8 BOM and prefixes spreadsheet formula-like values with an apostrophe.
JSON preserves values. Exports may contain private inventory data.

## Network profiles

GET/POST /api/network-profiles lists or creates profiles; PUT/DELETE
/api/network-profiles/{id} replaces or removes them. Profiles store a unique
name, canonical IPv4 CIDR (maximum /20), optional interface IP and description,
workers (1–16), and DNS resolution preference. Creation and replacement check
the configured network policy. A saved profile is not permission to probe:
actual scans still require authorization, current policy and interface checks.
The UI does not enable large scans automatically.

## Monitoring

GET /api/monitoring/config exposes effective non-secret settings and local
scheduler state. Configuration remains deployment-managed, not editable via API.
Monitoring device selection uses a bounded recent inventory; any other device
can be opened from Devices and linked to its health history.

## Upgrade and security

Back up PostgreSQL before applying migrations 9bfce20ab713, af13d10c982a and
ab920bf341cd. These add nullable columns and new tables. Do not downgrade
the schema casually: downgrades remove operator metadata, audit history and
profiles. Keep a verified pre-upgrade backup and test rollback in isolation.
Use the release's verified image digests and explicit Helm frontend settings.

Management endpoints use existing optional API-key protection. This is a
single-operator trusted lab, not multi-tenant RBAC. Do not expose it publicly.
Keep monitoring disabled unless authorized. The frontend stores keys in memory.
