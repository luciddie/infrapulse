# Interface monitoring (v1.6 candidate)

## Collection

Port history extends the existing read-only SNMPv3 and RouterOS collectors.
Operators must supply a validated configuration and an existing authorized
device ID. Credentials must come from deployment-managed secrets.

The Python entry points are:

- `app.services.snmp.service.discover_device(device_id, config, include_counters=True)`
- `app.services.routeros.service.discover_router(device_id, config, include_counters=True)`

Counter collection is opt-in. There is no automatic polling scheduler or
public collection trigger in this version. These are blocking entry points;
call outside an active asyncio event loop. Do not run against unauthorized
networks. RouterOS requires verified HTTPS and a least-privilege account.

## Storage and API

Alembic revision `f6a7b8c9d0e1` adds `interface_samples`. Raw counters use
NUMERIC(20,0) and are serialized as decimal strings in the API to preserve
unsigned 64-bit precision. Missing counters remain null. Samples are recorded
only for successful opted-in snapshots; partial or failed collections do not
imply a port outage. Collector identities remain separate.

Authenticated, read-only endpoints:

- GET /api/interfaces/{interface_id}/history?limit=100&offset=0
- GET /api/interfaces/{interface_id}/port-events?window_seconds=600

History is newest first, with an extra predecessor used to calculate rates at
page boundaries. Maximum history page size: 200. Event windows are bounded to
86400 seconds and 10000 samples. Offset pages are not immutable snapshots.

## Obsidian

Open Topology, select a known device, expand an interface and choose
View port monitoring. The graph requires topology evidence. The port panel
shows recorded rates, raw counters, utilization if speed is known, and recent
observed transitions. Refresh reads the database; it does not initiate a poll.

Rates are interval estimates. Missing measurements, long gaps, decreasing
counters, changed port identity or detected discontinuity can suppress rates.
RouterOS lacks the SNMP discontinuity marker and its rates are estimates;
available fields vary by device/firmware. Utilization is unavailable when
speed is unknown. Link transitions are observed changes between consecutive
samples, not guaranteed physical outages or actual flap cycles. No automatic
alerting is provided.

## Operations

Before upgrading, back up PostgreSQL and verify migration in an isolated
environment. Upgrade with `alembic upgrade head` using the project's normal
deployment configuration. Downgrading this revision to `e5f6a7b8c9d0` drops
the historical samples table and permanently removes its data; export or
back it up first. No automatic retention or pruning is implemented yet;
operators should plan storage and collection frequency before deployment.
No live hardware validation is claimed by mocked collector/browser tests.
