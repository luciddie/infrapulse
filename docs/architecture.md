# Architecture

InfraPulse separates application logic, persistence, observability and
deployment automation. The reference environment is a local single-node lab.

## Runtime components

```mermaid
flowchart TB
    Client[Trusted operator] --> API[FastAPI REST API]
    API --> Auth[Optional API key]
    Auth --> Discovery[Scan manager]
    Auth --> Policy[IPv4 target policy]
    Discovery --> Policy
    Scheduler[Single-process scheduler] --> Policy
    Policy --> Probes[ICMP TCP HTTP probes]
    Probes --> Repos[Repositories and incident managers]
    Repos --> DB[(PostgreSQL)]
    Repos --> Notify[Telegram after commit]
    Migration[Alembic one-shot migration] --> DB
    API --> DB
    Prom[Prometheus] --> Metrics[API metrics]
    Metrics --> DB
    Grafana --> Prom
    Prom --> Alertmanager
    Alertmanager --> Notify
```

API key checks protect /api routes; the network policy is enforced
before discovery and service/device probes. Scheduler and scan locks
are process-local. Database transactions persist incidents before direct
Telegram delivery. Health is independent of database readiness;
readiness checks connectivity, not complete schema compatibility.

## Compose topology

```mermaid
flowchart LR
    Host[Loopback-only host ports] --> App[API container]
    Host --> PG[(PostgreSQL)]
    Host --> P[Prometheus]
    Host --> G[Grafana]
    Host --> A[Alertmanager]
    PG --> M[One-shot migration]
    M --> App
    App --> PG
    P --> App
    G --> P
    P --> A
    PG --- V[(Postgres volume)]
    P --- PV[(Metrics volume)]
    G --- GV[(Grafana volume)]
    A --- AV[(Alertmanager volume)]
```

Startup dependencies are distinct from runtime connections.
Compose persists database and monitoring data in separate volumes.
The application runs as UID/GID 10001. Its container bridge is not
equivalent to a physical LAN interface.

## Kubernetes topology

```mermaid
flowchart TB
    Operator[Local port-forward] --> S[ClusterIP API service]
    S --> D[API Deployment]
    C[ConfigMap] --> D
    K[External Secrets] --> D
    K --> P[PostgreSQL StatefulSet]
    D --> PS[PostgreSQL service]
    J[Alembic migration Job] --> PS
    PS --> P
    P --> PVC[(PersistentVolumeClaim)]
```

Staged deployment prepares PostgreSQL, authenticates to the database,
runs the migration Job and then rolls out the API. Startup, liveness
and readiness probes have different responsibilities. A single-node
Kind environment validates pod replacement, PVC persistence, database
outage/recovery and configuration rollback. Kubernetes monitoring stack
deployment is not duplicated here. Optional network policy needs a
compatible CNI; application target filtering is not an egress firewall.

## Infrastructure ownership

- Ansible prepares a separate Compose deployment root, validates
  configuration and delegates releases to the deployment scripts.
- Terraform manages an isolated Docker bridge and four empty volumes,
  with local state, plan validation and guarded destruction.
- Helm owns Kubernetes workloads, not the existing Compose resources.
- These lab environments must not share destructive lifecycle operations.

See [deployment](deployment.md), [Kubernetes](kubernetes.md),
[Ansible](../ansible/README.md) and [Terraform](../terraform/README.md).
