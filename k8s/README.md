# InfraPulse Kubernetes (`k8s/`)

Canonical deployment configuration lives in [charts/infrapulse/](../charts/infrapulse/).

## Layout

- `kind-config.yaml` — Isolated single-node Kind cluster (`infrapulse-kind`, API server bound to `127.0.0.1`, node `kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed`).
- `scripts/verify_release.sh` — Verifies immutable GHCR digest against SLSA provenance and SPDX SBOM attestations.
- `scripts/deploy_staged.sh` — Runs the explicit 11-stage PostgreSQL -> Alembic migration Job -> InfraPulse API deployment.
- `scripts/verify_k8s_stack.sh` — Functional, persistence, DB outage recovery, and Helm rollback verification suite.
- `tests/install_k8s_tools.sh` — SHA-256-verified installer for `kind v0.33.0` and `helm v4.3.2`.
- `tests/k8s_guard.py` — Fail-closed Docker daemon, kubeconfig, context, node label, and manifest security guards.
- `tests/safe_cluster_destroy.py` — Guarded Kind cluster teardown script.
- `tests/validate_rendered_manifests.py` & `tests/test_k8s_safety.py` — Static manifest security checks and mocked negative unit tests.

See [docs/kubernetes.md](../docs/kubernetes.md) for full architecture, operations, and troubleshooting documentation.
