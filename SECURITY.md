# Security Policy

## Reporting a Vulnerability

Please report suspected security vulnerabilities privately to the repository maintainers via GitHub Security Advisories (`https://github.com/luciddie/infrapulse/security/advisories/new`) rather than opening a public issue.

## Supported Security Controls

- **API Authentication (`API_AUTH_ENABLED`, `API_KEY`):** Constant-time `X-API-Key` validation (`hmac.compare_digest`). In `ENVIRONMENT=production`, startup fails closed unless `API_AUTH_ENABLED=true` and a valid key (>= 32 ASCII non-whitespace characters) is configured.
- **Network Scope Policy (`NETWORK_POLICY_ENABLED`, `ALLOWED_NETWORKS`):** Enforces IPv4 CIDR allowlists prior to ICMP/TCP/HTTP probes and network discovery scans.
- **Rate Limiting (`RATE_LIMIT_ENABLED`, `RATE_LIMIT_REQUESTS`, `RATE_LIMIT_WINDOW_SECONDS`):** Protects `/api/*` endpoints with sliding-window throttling (`429 Too Many Requests` + `Retry-After`) while keeping `/health`, `/ready`, and `/metrics` accessible for probes.
- **Supply Chain & Containers:** GHCR images are signed with SLSA Provenance and SPDX SBOM attestations, scanned with Trivy, and run as non-root (`10001:10001` backend, unprivileged nginx frontend, `70:70` postgres) under Kubernetes `restricted` Pod Security Standards.
- **TLS & Secrets:** Production deployments must terminate TLS at Ingress or a reverse proxy (`charts/infrapulse/templates/ingress.yaml`), store credentials outside Git (Kubernetes Secrets, Ansible Vault, `.env` with `0600`), and set explicit `GF_SECURITY_ADMIN_PASSWORD`.
