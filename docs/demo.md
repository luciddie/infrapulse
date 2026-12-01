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

Screenshots are not included yet; capture actual lab output rather
than constructing simulated screenshots. Crop out API keys,
local usernames, customer IPs and sensitive environment values.
