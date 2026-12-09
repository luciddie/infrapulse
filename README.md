# InfraPulse

**Network discovery, infrastructure monitoring and a reproducible DevOps delivery lab.**

[![Obsidian Frontend](https://github.com/luciddie/infrapulse/actions/workflows/frontend.yml/badge.svg?branch=main)](https://github.com/luciddie/infrapulse/actions/workflows/frontend.yml)
[![CI/CD](https://github.com/luciddie/infrapulse/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/luciddie/infrapulse/actions/workflows/ci.yml)
[![Kubernetes](https://github.com/luciddie/infrapulse/actions/workflows/kubernetes-validation.yml/badge.svg?branch=main)](https://github.com/luciddie/infrapulse/actions/workflows/kubernetes-validation.yml)
[![Ansible](https://github.com/luciddie/infrapulse/actions/workflows/ansible-validation.yml/badge.svg?branch=main)](https://github.com/luciddie/infrapulse/actions/workflows/ansible-validation.yml)
[![Terraform](https://github.com/luciddie/infrapulse/actions/workflows/terraform-validation.yml/badge.svg?branch=main)](https://github.com/luciddie/infrapulse/actions/workflows/terraform-validation.yml)

InfraPulse discovers IPv4 devices, monitors ICMP, TCP and HTTP services,
stores check history and incidents in PostgreSQL, and exposes a REST API
and operational metrics. It also demonstrates the complete delivery path
from source code to tested container images and isolated infrastructure.

This is a single-operator portfolio lab, not a hosted commercial service.
Local and CI environments have been exercised; a remote production
deployment and a high-availability SLA are not claimed.

## Obsidian web workspace

![InfraPulse Obsidian connected to the local Kubernetes lab](docs/images/obsidian-overview.png)

A responsive React and TypeScript interface for inventory, authorized network
discovery, service monitoring, device and service incidents, and scan history.

The screenshot shows the actual API response from the local Kind lab, with a
single fictional inventory device (192.0.2.17). The canvas is an illustrative
inventory view, not a physical topology map.

See the [device inventory](docs/images/obsidian-devices.png),
[mobile layout](docs/images/obsidian-mobile.png), and
[frontend setup and security boundaries](frontend/README.md).

The optional Docker Compose frontend serves the application on
http://127.0.0.1:8080. Helm integration is opt-in and requires an explicit
frontend image reference. Browser tests use intercepted API responses;
container smoke tests use an isolated fixture. The real local Kubernetes
runtime and browser navigation were also verified without initiating scans.

## Infrastructure management (v1.3.0)

- Server-side inventory search, status filtering, sorting and pagination.
- Operator-managed device names, category, location, floor, zone, asset tag and notes.
- Per-device metadata change history with before/after values.
- Saved network profiles with explicit scan authorization.
- CSV and JSON exports of matching inventory (up to 10,000 devices per request).
- Global device status totals and read-only effective monitoring configuration.

See [management API and operational boundaries](docs/infrastructure-management.md).
Existing screenshots show the earlier Obsidian workspace.

## Security and reliability hardening (v1.4.0)

- Fail-closed production authentication (`ENVIRONMENT=production` requires `API_AUTH_ENABLED=true` and >=32-char `API_KEY`), preserving safe local demo mode.

## Authentication & Session Management (v1.9.1)

- Argon2id password hashing and PostgreSQL-backed `HttpOnly` / `SameSite=Lax` sessions (`24h` standard, `30d` Remember me) surviving Backend and Docker restarts.
- Atomic initial administrator setup requiring `AUTH_BOOTSTRAP_TOKEN` or `API_KEY` (no default password), CSRF protection (`X-CSRF-Token`) on mutating requests including login/logout/setup, login rate limiting, account lockout, and audit logging.
- Obsidian Initial Setup, Login, sidebar user/logout, `Settings -> Account & Security` (password change, active session list & revocation), and local CLI recovery (`python -m app.cli.recover_admin`).
- Full backward compatibility for `X-API-Key`, `X-Agent-Token` (Windows Network Agent), and Network Allowlist.
- See [Authentication & Session Management](docs/AUTHENTICATION.md).
- Configurable sliding-window rate limiting on `/api/*` (`RATE_LIMIT_ENABLED`) and optional TLS-capable Helm Ingress.
- Parameterized Ansible security settings (`env.j2`), fail-closed Grafana admin password (`GF_SECURITY_ADMIN_PASSWORD`), and client-side `AbortController` protection in `DeviceEditor`.
- See [SECURITY.md](SECURITY.md), [threat model](docs/threat-model.md), and [audit design](docs/audit-design.md).

## Device identity and change detection (v1.5.0)

- Stable device UUID, conservative MAC-based identity matching and IP history.
- IP conflict observations, device groups, tags and site-aware inventory.
- Transactional discovery and monitoring events with filtered, paginated REST endpoints.
- Obsidian Events, Conflicts and Assets views, per-device network history and confirmed bulk updates.
- Inventory identity is heuristic, not proof of physical identity. The v1.5.0 baseline did not track port changes or topology.

See [management API](docs/infrastructure-management.md) for operational limits.

## Universal Network Operations & Windows Agent (v1.9.0)

- **Native Windows Network Agent** (`agent/windows_agent.py`): runs on a Windows host with physical LAN access while Backend/PostgreSQL remain isolated in Docker (`internal: true`). Automatically excludes VPN, WSL, Hyper-V, and VirtualBox virtual adapters, verifies OS IPv4 routes before scanning, enforces single-instance locking, supports segmented `/24` discovery with parent-CIDR boundary hosts, bounded reverse DNS, `ping_batch` monitoring priority, and `lease_token` fencing (`X-Agent-Token` auth).
- **Deployment Profiles**: `DEPLOYMENT_PROFILE` (`generic` default, `office`, `hotel`, `datacenter`, `custom`) and `SITE_NAME` keep InfraPulse a universal open-source platform while enabling optional hotel room mapping (`Hotel -> Building -> Section -> Floor -> Room -> Zone -> Device`, CSV import, MAC-based binding).
- **Device Intelligence & Vendor Database**: 13-category multi-signal classifier with manual override protection, Sber TV evidence states (`Confirmed TV`, `Probable TV`, `Unidentified Device` — never confirming by MAC OUI alone), and `/api/system/oui-status` + `/api/system/info` (`version`, `build_sha`, IEEE OUI record count & SHA-256).
- **Integrations & Segmentation Audit**: Cudy C200P export import (`import-only` status until live collector credentials are configured), read-only MikroTik/ORIGO status (`unconfigured` without credentials), Network Segmentation Audit (`/api/segmentation/audit`), and PostgreSQL-backed snapshot persistence (`integration_snapshots`).
- **Operations & Upgrade**: see [Windows Agent Guide](docs/WINDOWS_AGENT.md), [Hotel Deployment Guide](docs/HOTEL_DEPLOYMENT.md), and [Upgrade & Rollback Guide](docs/UPGRADE_AND_ROLLBACK.md) (`f8a9b0c1d2e3 -> c3d4e5f6a7b8`).
- **Known Limitations**: live MikroTik (`RouterOS`) and ORIGO switch collection require operator-supplied read-only credentials; Cudy C200P currently operates in `import-only` mode without controller credentials; `data/oui.csv` is excluded from Git and must be staged locally or mounted into the Backend container.

## Network intelligence and diagnostics (v1.8.0)

- Diagnostics: recorded evidence with freshness, provenance and explicit unknown states.
- Operator-confirmed ICMP and configured TCP probes, disabled by default.
- Incident correlation: bounded hypotheses, alternatives and missing evidence, not confirmed root causes.
- Explicit saved diagnostic snapshots with history filters and pagination.
- Network Operations: global recorded device/service counts, open incident counts and recent saved snapshot metadata.

Diagnostics and Operations require API authentication. Active diagnostics also requires enabled network policy and explicit authorized targets. No automatic remediation or arbitrary command execution is provided. See [diagnostics and operations API](docs/diagnostics-operations.md) for request formats, upgrade and safety boundaries. Existing screenshots show earlier lab versions.

## Network operations and automation (v1.7.0)

- Scheduled collection, port incident alerts and durable notification delivery.
- Encrypted configuration backups and configuration drift detection.
- RouterOS VLAN evidence, maintenance windows and suppression audit.
- Storage Management with read-only previews and explicitly enabled bounded cleanup of five simple history datasets.

New automation is disabled by default; configure authorized targets and API authentication before use. Review [retention operations](docs/data-retention.md) and [maintenance mode](docs/maintenance-mode.md) before deployment. Complex retention datasets remain preview-only.

## Network intelligence and topology (v1.6.0)

- Explicit, opt-in SNMPv3 and RouterOS read-only collectors for known authorized devices.
- Interface inventory, LLDP neighbor evidence, collection runs and conservative graph projection.
- Obsidian interactive Topology view with recorded interface inspection, traffic history and observed port transitions.
- Historical unsigned counters, interval RX/TX rates, utilization when interface speed is known, and error/discard rates.
- Authenticated read-only topology and port history APIs.

Collection is operator-invoked through Python entry points, not automatic polling.
No live hardware validation, port alerting or production deployment is claimed.
See [topology design](docs/topology-design.md) and [port monitoring](docs/port-monitoring.md).
Existing screenshots show earlier lab versions, not the new topology view.

## Live lab demonstration

![Swagger UI for InfraPulse 1.0.0, captured from the running local Kind deployment](docs/images/swagger-v1.png)

Actual local Kubernetes lab, not a production deployment or a mockup. The
historical OpenAPI specification contained 24 paths. See the [demonstration and verified
upgrade case](docs/demo.md) for runtime evidence and CI links.

## Architecture

```mermaid
flowchart LR
    User[Operator] --> UI[Obsidian / Nginx]
    UI --> API[FastAPI]
    User --> API
    API --> Security[API key and target policy]
    Security --> Discovery[Network discovery]
    Security --> Checks[ICMP / TCP / HTTP]
    Scheduler[Monitoring scheduler] --> Checks
    Discovery --> DB[(PostgreSQL)]
    Checks --> Incidents[Incident management]
    Incidents --> DB
    Incidents --> TG[Optional Telegram]
    API --> DB
    Prom[Prometheus] --> API
    Grafana --> Prom
    Prom --> AM[Alertmanager]
    AM --> TG
```

See [architecture and deployment boundaries](docs/architecture.md).

## Capabilities

| Application | Delivery and operations |
| --- | --- |
| IPv4 discovery, interface selection, MAC/vendor lookup | Multi-stage non-root Docker image |
| Persistent inventory and scan history | Compose stack and Alembic migrations |
| Scheduled ICMP/TCP/HTTP checks and latency analytics | Prometheus, Grafana and Alertmanager |
| Incident detection, deduplication and recovery | GitHub Actions, Trivy, SPDX SBOM, attestations |
| Opt-in topology and port history | Evidence-based graph, PostgreSQL samples and Obsidian inspector |
| Optional Telegram notifications | Digest-pinned deployment, backups and guarded rollback |
| Optional API key and IPv4 allowlist | Ansible configuration, Terraform resources, Kubernetes/Helm |

## Quick start (local Docker lab)

Requires Git, Docker Engine/Desktop and Docker Compose v2.
Use a fresh dedicated environment with free loopback ports.

```bash
git clone https://github.com/luciddie/infrapulse.git
cd infrapulse
cp .env.example .env
```

On Windows PowerShell use `Copy-Item .env.example .env` instead of `cp`.
Edit the private .env and replace POSTGRES_PASSWORD with a strong unique
password. Never commit credentials. Monitoring and Telegram are disabled
by default. Review [security controls](docs/security.md) before enabling
network discovery or access from another machine.

```bash
docker compose build
docker compose up -d
docker compose ps
```

PostgreSQL starts first, a one-shot migration container applies the
schema, and the API starts after migration succeeds. Do not start a
second host Uvicorn process on the same port.

| Interface | Local address |
| --- | --- |
| Swagger UI | http://127.0.0.1:8000/docs |
| Health / readiness | http://127.0.0.1:8000/health and /ready |
| Metrics | http://127.0.0.1:8000/metrics |
| Prometheus | http://127.0.0.1:9090 |
| Grafana | http://127.0.0.1:3000 |
| Alertmanager | http://127.0.0.1:9093 |

Change Grafana's initial administrator password immediately. For a safe
first walkthrough follow the [demo runbook](docs/demo.md). To stop your
dedicated lab, use `docker compose stop`; do not delete data volumes.

## Technology stack

Python 3.14, FastAPI, Uvicorn, SQLAlchemy, Pydantic, HTTPX,
PostgreSQL 17, Alembic, Pytest, Docker/Compose, Prometheus, Grafana,
Alertmanager, GitHub Actions, GHCR, Trivy, Ansible, Terraform,
Kubernetes (Kind) and Helm.

## Deployment models

| Model | Scope | Runbook |
| --- | --- | --- |
| Compose | Local application and monitoring stack | Quick start above |
| Registry deployment | Immutable image, backup, migration, guarded rollback | [Deployment](docs/deployment.md) |
| Ansible | Host prerequisites, configuration, isolated Compose deployment | [Ansible](ansible/README.md) |
| Terraform | Isolated Docker bridge and four volumes, state and drift validation | [Terraform](terraform/README.md) |
| Kubernetes | Single-node Kind, Helm, PostgreSQL PVC and migration Job | [Kubernetes](docs/kubernetes.md) |

These are separate lab lifecycles, not five layers of one production cluster.
Terraform does not provision cloud VMs or the Kubernetes cluster.

## CI/CD and evidence

[Delivery pipeline](docs/ci-cd.md) | [GitHub Actions](https://github.com/luciddie/infrapulse/actions)

At the security-hardening baseline (main commit `3ea4394`):
145 backend tests, 7 Prometheus alert scenarios, 11 Kubernetes safety
tests and 17 Ansible security/locking tests were validated in the project.
All five main workflows passed; 16 required status checks protect main.
The protected Compose runtime test confirmed HTTP 401/403/200 behavior.
Kubernetes protected-mode configuration was validated statically.

Published image: `ghcr.io/luciddie/infrapulse`.
Deploy immutable digests after verifying provenance and SBOM rather
than relying on the mutable latest tag. See the delivery runbook.

## Repository layout

```text
app/                 FastAPI, repositories, monitoring and security
migrations/          Alembic schema history
tests/               Backend and Prometheus regression tests
monitoring/          Prometheus, Grafana and Alertmanager configuration
scripts/             Deployment, rollback and integration checks
ansible/             Configuration management
terraform/           Isolated Docker infrastructure module
charts/infrapulse/   Helm chart
k8s/                 Staged deployment and resilience checks
.github/workflows/   CI/CD and infrastructure validation
docs/                Architecture and operator runbooks
```

## Security and limitations

- API key authentication and the IPv4 target allowlist are optional;
  enable them explicitly for the protected lab. Probes, metrics and
  documentation remain accessible.
- Docker bridge discovery cannot discover physical LAN MAC addresses
  beyond the container network. Scan only networks you administer.
- Single-process scheduler; no distributed job coordination or HA database.
- No per-user RBAC, persistent notification retry queue
  or public production security guarantee.
- Trivy blocks fixable high/critical findings; unfixed findings remain
  visible in reports.

Read [Security](docs/security.md), [reporting policy](SECURITY.md) and
[release history](CHANGELOG.md). Historical implementation notes are
available in [the archived development README](docs/development-history.md).

Licensed under the [MIT License](LICENSE).
