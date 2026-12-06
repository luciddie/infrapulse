# Diagnostics and operations API (v1.8.0)

## Requirements and safety

Use a trusted single-operator deployment. Diagnostics and Operations require
API_AUTH_ENABLED=true and a configured API_KEY (at least 32 characters).
Send the key in the X-API-Key header; do not put it in URLs or commit it.
ACTIVE_DIAGNOSTICS_ENABLED defaults to false. Enabling active diagnostics
also requires NETWORK_POLICY_ENABLED=true and authorized target networks.
Review the existing network policy and deployment settings before enabling it.
Do not enable probes simply to view recorded evidence.

## Endpoints

All device identifiers below are stable inventory UUIDs, not numeric IDs or IP addresses.

| Method | Path | Behavior |
| --- | --- | --- |
| GET | /api/diagnostics/devices/{device_uid} | Bounded recorded evidence |
| GET | /api/diagnostics/devices/{device_uid}/correlation | Evidence-based hypotheses |
| POST | /api/diagnostics/devices/{device_uid}/probes | One explicitly confirmed probe |
| POST | /api/diagnostics/devices/{device_uid}/history | Collect and save a new snapshot |
| GET | /api/diagnostics/devices/{device_uid}/history | Filtered saved snapshots |
| GET | /api/diagnostics/devices/{device_uid}/history/{run_uid} | One saved snapshot |
| GET | /api/operations/overview | Aggregate recorded infrastructure state |

Passive evidence includes health, services, open incidents and topology observations.
Freshness, missing evidence and source references qualify the observations.
Neither passive evidence nor correlation performs network probes. Correlation
returns possible explanations, not confirmed root causes.

## Explicit active probes

POST to the probes endpoint with JSON:

    {"confirm": true}

This selects ICMP. To select an existing enabled TCP service on the same device:

    {"confirm": true, "service_id": 7}

The numeric service ID is an example, not a known target. HTTP active probes are
not supported. Arbitrary addresses, commands and URLs are not accepted.
The backend validates target authorization and identity and bounds execution.
A TCP probe uses at most a three-second connection timeout.
A successful probe does not establish application availability or physical identity.

A probe is not saved by default. Do not retry an uncertain POST automatically:
the operation may have executed even if the response was lost.

## Saved diagnostic history

POST JSON to the history endpoint to collect a fresh passive or correlation snapshot:

    {"kind": "passive"}
    {"kind": "correlation"}

To collect and persist a new active probe in one request:

    {"kind": "active", "probe": {"confirm": true, "service_id": 7}}

These are separate request examples. Successful saves return HTTP 201 and a
versioned server-generated result. A save is a new collection, not persistence
of a previously displayed client response.

History supports kind, since, until, limit (1-100, default 20), and before
(the last run UUID from the previous page, with the same filters).
Use timezone-aware timestamps for since and until. Results are ordered newest
first by creation time and run UUID. The response includes entries and has_more.
Each entry contains run_uid, device_uid, kind, created_at, observed_at,
schema_version and result. History survives independently of current inventory.
Diagnostic retention is preview-only; no HTTP deletion endpoint is provided.

## Network Operations

The overview returns observed_at, devices, services, open_incidents,
recent_snapshots and recent_snapshots_truncated. Device counts reflect recorded
inventory states; service counts distinguish enabled and disabled services and
recorded healthy, failed and unknown states among enabled services.
Incident counts are records, not unique affected devices; categories can overlap.
Up to 20 recent saved snapshots include metadata only, not full result payloads.
A read-only repeatable-read PostgreSQL transaction provides a consistent view.
No live probes, time-weighted uptime or end-to-end availability are inferred.

## Errors and UI

Authentication and policy denials, invalid requests, missing records, target
changes, capacity limits and unavailable database operations can produce
401, 403, 404, 409, 422, 429 or 503 responses. Do not expose keys or raw
connection errors in client logs. Obsidian keeps the key in memory, and
requires explicit probe confirmation. Device selection is limited to loaded
inventory; use the inspector shortcut for other devices found via inventory search.
History displays the versioned JSON payload. Uncertain probe acknowledgement
is scoped to the mounted component. Unsaved probes are absent from history.

## Upgrade and rollback

Before upgrading, verify a database backup and review the deployment configuration.
The migration f8a9b0c1d2e3 follows e7f8a9b0c1d2 and adds diagnostic_runs with
versioned JSONB results and indexes for device/kind/time queries.
Apply migrations using the existing documented deployment procedure.
Downgrading this revision drops diagnostic_runs and permanently removes saved
diagnostic snapshots unless restored from backup. Test upgrade and rollback
on a disposable database before deploying. Production deployment and live
hardware validation are not claimed.
