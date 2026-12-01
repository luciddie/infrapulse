# Portfolio demonstration

Use a dedicated local lab. No customer data, real hotel addresses,
credentials or real infrastructure screenshots should appear in the
public portfolio. Do not run scans against external networks.

## Five-minute walkthrough

1. Show the architecture diagram and the five GitHub Actions workflows.
2. Start a fresh Compose lab following the README. Keep monitoring and
   Telegram disabled. Confirm migration completion and container health.
3. Open Swagger UI at http://127.0.0.1:8000/docs and demonstrate
   /health, /ready and /api/devices. A fresh database may be empty.
4. In the dedicated lab only, enable the optional API key and allowlist
   127.0.0.1/32 following the security guide. Recreate only that lab's
   app container with the new environment. Demonstrate a missing key
   returning 401 and an authorized request returning 200. A request
   for 192.0.2.0/24 should return 403 without probing any address.
5. Demonstrate Prometheus Targets, the provisioned Grafana dashboard
   and Alertmanager on their loopback ports. Empty inventory or sparse
   metrics are expected until checks occur. Do not present synthetic
   values as live production monitoring.
6. Show the historical CI logs for protected Compose, PostgreSQL
   recovery, Terraform and Ansible. Show verified image attestations.
7. For Kubernetes, use the separate Kind runbook and show existing
   read-only workload status. Do not delete pods, change releases or
   run destructive tests in an unrelated cluster.

## Evidence capture checklist

- Swagger endpoint list and sanitized responses.
- Grafana infrastructure overview (only fictional or lab data).
- Prometheus target status.
- GitHub Actions jobs and protected Compose E2E logs.
- Kubernetes deployments, StatefulSet, PVC and completed migration Job.
- Provenance and SBOM verification output without credentials.

The verified Swagger screenshot below was captured from the live local lab.
Capture actual lab output rather than constructing simulated screenshots. Crop out API keys,
local usernames, customer IPs and sensitive environment values.


## Verified local runtime: 1.0.0

![Actual Swagger UI from the local Kind lab](images/swagger-v1.png)

The December 2, 2026 lab upgrade from 0.1.0 to 1.0.0 reached Helm revision 9.
Post-upgrade observations:

| Check | Result |
| --- | --- |
| Application Deployment | 1/1 Ready |
| PostgreSQL StatefulSet | 1/1 Ready |
| Persistent volume | Bound, 1 GiB, same PVC identity |
| Migration Job | Complete |
| API health and readiness | Healthy, database connected |
| OpenAPI | Version 1.0.0, 24 paths |
| Inventory | One fictional record, preserved |
| PostgreSQL pod and schema | Unchanged |

### Upgrade and recovery case

A pre-upgrade PostgreSQL custom-format backup was created with restrictive
permissions, and its archive listing and SHA-256 checksum were checked.
A restore of this particular backup was not performed.

The first upgrade using `--reuse-values` failed during Helm template
rendering because the previous chart's values did not include the new
`app.security` section. Rollback to revision 7 succeeded and produced
revision 8. The corrected upgrade used `--reset-then-reuse-values` and an
explicit verified application image digest. After a successful server-side
Helm dry run, revision 9 deployed successfully. The application version,
readiness, unchanged database schema, PVC identity and device count were
verified. This was a single-node lab, not a production availability test.

### CI evidence

All five workflows succeeded on main commit `f55f4bc` following the
license update:

- [CI/CD](https://github.com/luciddie/infrapulse/actions/runs/46648198080)
- [Kubernetes](https://github.com/luciddie/infrapulse/actions/runs/46648198017)
- [Terraform](https://github.com/luciddie/infrapulse/actions/runs/46648198007)
- [Ansible](https://github.com/luciddie/infrapulse/actions/runs/46648198154)
- [Deployment](https://github.com/luciddie/infrapulse/actions/runs/46648198542)

See [CI/CD documentation](ci-cd.md) for the application image provenance
and SBOM evidence. Grafana screenshots are intentionally omitted until
a dedicated fictional-data monitoring lab can be verified.
