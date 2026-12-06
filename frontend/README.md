# InfraPulse Obsidian

React/TypeScript web client for the InfraPulse API. The inventory canvas is an illustrative view, not a physical network map.

## Development

From this directory run `npm ci`, `npm run build`, and `npm test` (local Google Chrome required; CI uses Playwright Chromium). Vite binds to loopback and proxies API requests to 127.0.0.1:18000. For the existing local Kind lab, run the documented kubectl port-forward in a separate terminal before `npm run dev`.

## Local Docker lab

From repository root, with the documented local backend configuration, use:

```sh
docker compose -f compose.yml -f compose.frontend.yml up -d --build frontend
```

Open http://127.0.0.1:8080. This starts dependencies if needed; do not run it against an unrelated or production deployment. The UI container uses a pinned unprivileged Nginx image, same-origin API proxy, read-only filesystem and a loopback host port. No API credentials are baked into the image. An API key entered in Settings stays in memory until reload. Use trusted-operator lab only; TLS and multi-user authorization are not provided.

Tests intercept API calls and do not probe real networks. Frontend container health checks only Nginx; backend readiness is checked separately.

## Registry delivery

Main-branch CI publishes the exact tested frontend image to ghcr.io/luciddie/infrapulse-frontend using a commit-SHA tag and build provenance. Use the verified digest from CI or release notes. The local Compose example builds from source; the Helm image reference can use the registry digest. Registry access may require authentication if the package is private.

## Kubernetes lab

The Helm chart defaults to frontend.enabled=false. When enabled, set
frontend.image.reference to a trusted built image (prefer a verified digest).
For a local Kind lab, load the locally built image into the named cluster
before enabling the frontend. Review the rendered manifests and the current
release values before upgrading. The UI service is ClusterIP only; use a
loopback kubectl port-forward to service/infrapulse-frontend 8080:8080.
NetworkPolicy enforcement requires a supporting CNI. No public ingress or
TLS is configured by this chart.

Local validation: four Playwright tests, production build, isolated Docker
smoke tests, Helm lint with frontend disabled and enabled, Kubernetes server
dry run, temporary frontend rollout and live API proxy, and live browser
navigation. No actual scan was initiated during these tests.

## Workspace features in v1.2.0

- Inventory filtering, sorting and pagination operate on at most 500 loaded
  devices. They do not search the entire database.
- Discovery supports explicit server interface selection and requires operator
  authorization. Submitted scan state survives navigation within the workspace,
  but not a full browser reload. If submission outcome is uncertain, consult
  History before retrying. The backend remains responsible for target policy
  and concurrent scan rejection.
- Completed scan results use the live scan manager endpoint. Older historical
  scans may have no available result payload; an unavailable result is shown
  as an error rather than invented data.
- Health summaries use up to 50 recorded checks. A successful-check percentage
  is not a time-weighted availability SLA. Missing latency measurements are
  shown separately from measured values.
- Incidents are filtered within the loaded device and service incident sets,
  up to 100 records per category.
- Ten Playwright scenarios cover navigation, API authentication, mobile
  layout, scan state and selected interface, uncertain submission outcomes,
  inventory pagination, scan results, health charts and incident filtering.
  Scan requests in these tests are intercepted; no real network is scanned.

## Workspace features in v1.5.0

- Events: filtered, paginated discovery and monitoring timeline.
- Device inspector: stable UID, IP history and network events alongside metadata audit.
- Conflicts: read-only IP conflict observations.
- Assets: inventory reports, group creation and confirmed bulk changes by explicit device IDs.
- Browser tests intercept API requests. Group deletion and removal of membership are API-only; bulk blank metadata fields are not cleared.

## Workspace features in v1.6.0

- Topology: paginated evidence graph, zoom/pan, filters and device/link details.
- Interface inspector: recorded status and port monitoring on demand.
- Port history: RX/TX rates, utilization when known, exact raw byte counters, missing-data and quality indicators, recent observed transitions.
- Refresh reads stored observations; it does not initiate a network poll. Filters are page-local, and the graph is not proof of physical cabling.
- See [port monitoring](../docs/port-monitoring.md) for collection prerequisites and limitations.

## Workspace features in v1.7.0

The operator workspace includes port incidents, configuration archive metadata and drift comparisons, VLAN inventory, maintenance windows and Storage Management. Storage previews are read-only; deletion is controlled solely by explicit backend deployment policy. No real-network or production deployment claim is made by browser fixtures.

## Workspace features in v1.8.0

- Diagnostics: select a loaded inventory UUID or open diagnostics from the device inspector. Read recorded evidence and correlation hypotheses without network probes.
- Active probes require explicit confirmation; only ICMP and configured TCP services are supported. Optional persistence creates a new saved probe snapshot.
- History: filter and paginate saved snapshots; inspect the versioned JSON result. Passive/correlation save collects a new snapshot.
- Operations: authenticated read-only inventory/service status distributions, open incident counts and latest 20 saved snapshot metadata. No historical uptime or real-time reachability is inferred.
- API keys remain in browser memory. Failed or uncertain probe requests are not automatically retried; inspect history before retrying. Uncertainty acknowledgement is scoped to the mounted component.
- Browser tests intercept API responses; live hardware validation is not claimed.
