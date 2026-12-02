# InfraPulse Threat Model & Deployment Hardening Guide

## 1. System Trust Boundaries

1. **Operator Browser -> Frontend / Ingress (`:8080` / `:443`)**: Untrusted transport unless terminated with TLS. Local Kind lab binds strictly to `127.0.0.1` via `kubectl port-forward`.
2. **Frontend Nginx -> FastAPI Backend (`:8000`)**: Proxies `/api/*`, `/health`, `/ready`; enforces CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and 64 KB body limit.
3. **FastAPI Backend -> PostgreSQL (`:5432`)**: Authenticated via `POSTGRES_PASSWORD` (Kubernetes `Secret` / `.env` / Ansible Vault).
4. **FastAPI Backend -> Target Networks (ICMP/TCP/HTTP)**: High-risk boundary — mitigated by `NETWORK_POLICY_ENABLED=true` + `ALLOWED_NETWORKS` and explicit scan authorization checks.

## 2. Threats & Mitigations

| Threat | Mitigation | Residual Risk / Notes |
| :--- | :--- | :--- |
| Unauthenticated API access / network scan abuse | `ENVIRONMENT=production` fails closed unless `API_AUTH_ENABLED=true` with >=32-char `API_KEY`; `NETWORK_POLICY_ENABLED` allowlists CIDRs | Single shared static API key in v1.4.0; per-operator RBAC/OIDC planned for future release |
| API brute force / DoS | `RATE_LIMIT_ENABLED=true` sliding-window limiter (`429` + `Retry-After`) on `/api/*` | In-memory per-pod limiter; multi-replica prod needs shared store or Ingress rate limiting |
| Plaintext traffic interception | Helm `ingress` template supports TLS (`ingress.tls`); local lab restricted to `127.0.0.1` | Local Kind cluster has no Ingress controller installed by default |
| Credential leakage in Git/Ansible/Grafana | Secrets excluded via `.gitignore`; `env.j2` templates security vars without hardcoded overrides; `GF_SECURITY_ADMIN_PASSWORD` required | Standard Kubernetes Secrets are base64-encoded (enable etcd encryption at rest in prod) |
| Privilege escalation in containers | Non-root UIDs (`10001`, `70`), `readOnlyRootFilesystem: true`, `drop: ["ALL"]`, `RuntimeDefault` seccomp, `restricted` PSS | Kind's default `kindnet` CNI does not enforce `NetworkPolicy` (use Cilium/Calico in prod) |

## 3. Local Kind Lab vs Production Differences

- **Local Kind (`infrapulse-kind`):** Single control-plane node, `1` replica (`maxSurge: 0`), `local-path` StorageClass (`ReclaimPolicy: Delete`), `127.0.0.1` port-forward, `ENVIRONMENT=development` (`API_AUTH_ENABLED=false` allowed for isolated lab).
- **Production:** Must set `ENVIRONMENT=production`, `API_AUTH_ENABLED=true`, `NETWORK_POLICY_ENABLED=true`, `RATE_LIMIT_ENABLED=true`, TLS Ingress, policy-enforcing CNI, encrypted backups, and external HA PostgreSQL.
