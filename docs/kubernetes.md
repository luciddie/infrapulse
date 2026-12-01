# InfraPulse Kubernetes Infrastructure (Stage 17)

## 1. Architecture Overview

InfraPulse on Kubernetes uses a **single canonical Helm chart** (`charts/infrapulse/`) paired with an explicit **11-stage deployment script** (`k8s/scripts/deploy_staged.sh`) and an isolated local Kind cluster (`infrapulse-kind`).

Minimal local profile components:
- **Namespace:** `infrapulse` enforcing Pod Security Standards (`restricted`, pinned to `v1.36`).
- **PostgreSQL (`StatefulSet/postgres`):** `1` replica (`postgres:17-alpine@sha256:e80acae3f1109e8e4533618b594918936f2858c63afc7204c4773148a673add8`), headless Service `postgres:5432`, dedicated PVC (`1Gi`), `PGDATA=/var/lib/postgresql/data/pgdata`.
- **Alembic Migration (`Job/infrapulse-migrate-*`):** Explicit release-specific Job running `alembic upgrade head` with the target app image before app rollout.
- **InfraPulse API (`Deployment/infrapulse-app`):** `1` replica (`ghcr.io/luciddie/infrapulse@sha256:da05c852dd3a499c4fd4312eaa733cdcf78a572f7fdeacd71816490c34777783`), `ClusterIP` Service `infrapulse-app:8000`, monitoring and Telegram disabled by default.

Prometheus, Grafana, Alertmanager, and Metrics Server are **disabled** in the minimal local profile to stay safely within the `3.6 GiB` WSL2 memory ceiling alongside the existing development Docker stack.

The chart now defaults to the attested 1.0.0 image built from main commit 1b75f193adda48ec910e5964eef6053726be8667. The existing local Stage 17 cluster was not upgraded. Protected runtime checks passed in isolated CI using a CI-built image of the release source. See [CI/CD evidence](ci-cd.md).

## 2. Kind, `kubectl`, and Helm

- `kubectl v1.36.1` (`/usr/local/bin/kubectl`)
- `kind v0.33.0` (`~/.local/bin/kind`), node `kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed`
- `helm v4.3.2` (`~/.local/bin/helm`)

`k8s/tests/install_k8s_tools.sh` verifies exact SHA-256 checksums against official release assets before installing into `~/.local/bin`.

## 3. Namespaces, Contexts, and Isolation

- Dedicated kubeconfig: `~/.kube/infrapulse-kind.config` (`0600`).
- Expected context: `kind-infrapulse-kind`, API server bound to `127.0.0.1` (`networking.apiServerAddress: "127.0.0.1"` in `k8s/kind-config.yaml`).
- Every `kubectl` and `helm` command passes `--kubeconfig` and `--context` / `--kube-context` explicitly.
- `k8s/tests/k8s_guard.py` verifies the kubeconfig endpoint (`127.0.0.1`), context name, Docker context (`default`), and Kind node container label (`io.x-k8s.kind.cluster`) before mutations.

## 4. Pods, Deployments, Services, and DNS

- `Deployment/infrapulse-app` manages `infrapulse-app` Pods with `RollingUpdate` (`maxSurge: 0`, `maxUnavailable: 1`) so a single-node, single-replica lab never surges two API Pods simultaneously.
- **Availability tradeoff:** Because `maxSurge: 0` and `replicas: 1`, updates briefly terminate the old Pod before starting the new Pod; zero-downtime is not claimed on a single-node, single-replica lab.
- Internal DNS resolves `postgres.infrapulse.svc.cluster.local:5432` and `infrapulse-app.infrapulse.svc.cluster.local:8000`.
- Local access uses loopback port-forwarding (`kubectl port-forward -n infrapulse svc/infrapulse-app 18000:8000 --address 127.0.0.1`), avoiding `5432`, `9090`, `3000`, and `9093` used by Docker Compose.

## 5. StatefulSets, PVCs, and Local Storage Limitations

- `StatefulSet/postgres` binds a `1Gi` `ReadWriteOnce` PVC via Kind's default `standard` (`rancher.io/local-path`) StorageClass.
- StatefulSet-generated PVCs use Kubernetes retention behavior (Retain by default); a Helm annotation on the claim template alone is not a retention guarantee. Inspect the live retention policy before changes. The default StorageClass reclaim policy is Delete; deleting the PVC or namespace can destroy data.
- **Local storage limitation:** Kind local-path PVs reside inside the `infrapulse-kind-control-plane` container and **do not survive cluster deletion**.

## 6. Secrets and ConfigMaps

- Non-secret configuration lives in `ConfigMap/infrapulse-config` (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `MONITORING_ENABLED=false`, `TELEGRAM_ENABLED=false`, etc.).
- `Secret/infrapulse-secrets` is created **outside Helm** with disposable lab credentials and referenced via `existingSecret`. Never pass secrets via `helm --set` or commit them to Git.
- **Kubernetes Secret limitation:** Standard Kubernetes `Secret` objects are base64-encoded (not encrypted at rest unless etcd encryption is configured) and must never hold production credentials in a local lab.

## 7. Migration Jobs and Rollback Boundaries

1. Create/label namespace `infrapulse` (`restricted` `v1.36`).
2. Create external `Secret/infrapulse-secrets`.
3. Install Helm chart with `--set app.enabled=false` (PostgreSQL + PVC + ConfigMap + ServiceAccount).
4. Wait for `StatefulSet/postgres` readiness and run an authenticated TCP SQL query (`SELECT 1`).
5. Run release-specific `Job/infrapulse-migrate-<timestamp>` (`alembic upgrade head`, `activeDeadlineSeconds: 180`, `backoffLimit: 2`, `MONITORING_ENABLED=false`, `TELEGRAM_ENABLED=false`).
6. Verify the database revision equals the single Alembic head of the target image.
7. Upgrade Helm release with `--set app.enabled=true` and verify `/health`, `/ready`, `/metrics`.

- Kubernetes Jobs provide **at-least-once** execution, not exactly-once; Alembic migrations must remain idempotent.
- **Helm rollback does not reverse database migrations** and automatic `alembic downgrade` is never performed. The local rollback test injects an invalid DB host and restores the preceding configuration with the same application image; it does not demonstrate a version upgrade.

## 8. Probes, RBAC, Security Contexts, and Resource Management

- `startupProbe`: `GET /health` (`8000`)
- `livenessProbe`: `GET /health` (`8000`) — keeps the app running during transient PostgreSQL outages.
- `readinessProbe`: `GET /ready` (`8000`, `check_database()`) — removes the Pod from Service endpoints when PostgreSQL is unreachable and restores it on recovery.
- `automountServiceAccountToken: false`, `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, `seccompProfile.type: RuntimeDefault`.
- `infrapulse-app` runs as UID/GID `10001` with `readOnlyRootFilesystem: true` and `emptyDir` mounted at `/tmp`.
- `postgres` runs as UID/GID `70` (`fsGroup: 70`).
- Explicit CPU/memory requests (`100m`/`128Mi`) and limits (`500m`/`256Mi`) per container.
- Note: `NetworkPolicy` manifests (`networkPolicy.enabled`) are structurally validated only when enabled; Kind's default `kindnet` CNI does not enforce `NetworkPolicy`.

## 9. Self-Healing, Rolling Updates, Rollback, and Troubleshooting

- Deleting `infrapulse-app` Pod triggers ReplicaSet self-healing; deleting `postgres-0` triggers StatefulSet replacement while reattaching the PVC.
- Inspect state with `kubectl get pods,pvc,events -n infrapulse`, `kubectl describe`, and `kubectl logs`.

## 10. Safe Cluster Deletion

Deletion destroys local database storage. Back up and verify restore separately, obtain explicit approval, and set APPROVED_NODE_ID to the previously recorded and approved full 64-character Docker node ID. Do not derive approval from the current node name alone. Example only:
```bash
python3 k8s/tests/safe_cluster_destroy.py \
  --cluster-name infrapulse-kind \
  --kubeconfig ~/.kube/infrapulse-kind.config \
  --expected-node-id "$APPROVED_NODE_ID" \
  --confirm-cluster-destroy infrapulse-kind
```
Never delete the shared `kind` Docker network manually.

## 11. Local vs CI-Tested Functionality & Maintenance Note

- **Local minimal profile:** Verified tool installation, Helm static checks, safety unit tests, and single-node Kind staged deployment + functional/resilience checks (verified locally on 2026-12-01).
- **CI (`kubernetes-validation.yml`):** Static validation + ephemeral Kind cluster (`infrapulse-ci-<run_id>-<run_attempt>`) integration on `ubuntu-latest`.
- **Known maintenance item (out of scope for Stage 17):** `.github/workflows/ci.yml` line 527 uses `actions/attest-sbom@c604332985a26aa8cf1bdc465b92731239ec6b9e # v4.1.0`, which emits a deprecation warning recommending migration to `actions/attest`. Tracked separately; untouched in Stage 17.

## 12. Local integration evidence and recovery limitations

On 2026-12-01 the six-part resilience suite completed with exit code 0 in approximately 122 seconds. Application and PostgreSQL Pods were replaced, the PVC/PV and Alembic revision e47d2457841d were retained, and the fictional record 192.0.2.17 (ID 1) remained accessible. During database outage, readiness returned 503, liveness returned 200, ready Service endpoints became empty, and app restart count remained zero. Helm revision 6 introduced an invalid database host; rollback to revision 5 created deployed revision 7. These are local lab results, not production HA guarantees. CI integration subsequently passed; the local evidence above used the earlier Stage 17 image.

The test and deployment scripts share a single-operator local flock. The verification script attempts PostgreSQL and Helm recovery on EXIT, INT and TERM; SIGKILL, host failure or loss of API connectivity can prevent recovery. Inspect the dedicated cluster and restore the known lab configuration manually if interrupted. Do not run these tests against production.
