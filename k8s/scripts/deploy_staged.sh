#!/usr/bin/env bash
set -euo pipefail

# Explicit 11-stage InfraPulse deployment procedure for an isolated Kind cluster.
# Requires pre-created Kind cluster and validated kubeconfig.
# Usage: bash k8s/scripts/deploy_staged.sh <kubeconfig> <context> <image_ref> [release_name] [namespace]

KUBECONFIG_PATH="${1:-}"
KUBE_CONTEXT="${2:-}"
APP_IMAGE_REF="${3:-}"
RELEASE_NAME="${4:-infrapulse}"
NAMESPACE="${5:-infrapulse}"

if [[ -z "${KUBECONFIG_PATH}" || -z "${KUBE_CONTEXT}" || -z "${APP_IMAGE_REF}" ]]; then
  echo "ERROR: Usage: $0 <kubeconfig> <context> <image_ref> [release_name] [namespace]" >&2
  exit 1
fi

if [[ ! -f "${KUBECONFIG_PATH}" ]]; then
  echo "ERROR: Kubeconfig not found: ${KUBECONFIG_PATH}" >&2
  exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CHART_DIR="${REPO_ROOT}/charts/infrapulse"

if [[ "${APP_IMAGE_REF}" == *"@"* ]]; then
  APP_REPO="${APP_IMAGE_REF%@*}"
  APP_DIGEST="${APP_IMAGE_REF#*@}"
  APP_TAG=""
else
  APP_REPO="${APP_IMAGE_REF%:*}"
  APP_TAG="${APP_IMAGE_REF##*:}"
  APP_DIGEST=""
fi

kctl() {
  kubectl --kubeconfig "${KUBECONFIG_PATH}" --context "${KUBE_CONTEXT}" "$@"
}

hlm() {
  helm --kubeconfig "${KUBECONFIG_PATH}" --kube-context "${KUBE_CONTEXT}" "$@"
}

# Reject non-lab targets before any mutation.
[[ "${NAMESPACE}" == infrapulse && "${RELEASE_NAME}" == infrapulse ]]
CLUSTER="${KUBE_CONTEXT#kind-}"
[[ "${KUBE_CONTEXT}" == "kind-${CLUSTER}" ]]
python3 - "${REPO_ROOT}/k8s/tests" "${KUBECONFIG_PATH}" "${CLUSTER}" <<'PYGUARD'
import sys
sys.path.insert(0, sys.argv[1])
from k8s_guard import verify_docker_endpoint, verify_kubeconfig_and_context, verify_kind_node_container
verify_docker_endpoint()
verify_kubeconfig_and_context(sys.argv[2], sys.argv[3], allow_ci=True)
verify_kind_node_container(sys.argv[3], allow_ci=True)
PYGUARD

# Single-operator local deployment lock (does not provide distributed multi-operator coordination).
LOCK_DIR="${HOME}/.local/share/infrapulse-k8s"
mkdir -p "${LOCK_DIR}"
chmod 700 "${LOCK_DIR}"
LOCK_FILE="${LOCK_DIR}/${RELEASE_NAME}.deploy.lock"
exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
  echo "ERROR: Another local deployment holds lock ${LOCK_FILE}." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d)"
chmod 700 "${TMP_DIR}"
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

echo "=== Stage 1: Create and label dedicated namespace ${NAMESPACE} ==="
kctl create namespace "${NAMESPACE}" --dry-run=client -o yaml | kctl apply -f -
kctl label namespace "${NAMESPACE}" \
  pod-security.kubernetes.io/enforce=restricted \
  pod-security.kubernetes.io/enforce-version=v1.36 \
  pod-security.kubernetes.io/audit=restricted \
  pod-security.kubernetes.io/audit-version=v1.36 \
  pod-security.kubernetes.io/warn=restricted \
  pod-security.kubernetes.io/warn-version=v1.36 \
  --overwrite

echo "=== Stage 2 & 3: Ensure disposable lab Secret infrapulse-secrets (fail-closed) ==="
SECRET_ERR=""
if SECRET_ERR="$(kctl get secret infrapulse-secrets --namespace "${NAMESPACE}" -o jsonpath='{.metadata.labels.app\.kubernetes\.io/part-of}' 2>&1)"; then
  if [[ "${SECRET_ERR}" != "infrapulse" ]]; then
    echo "ERROR: Pre-existing Secret infrapulse-secrets lacks expected label app.kubernetes.io/part-of=infrapulse (got '${SECRET_ERR}')." >&2
    exit 1
  fi
  echo "Secret infrapulse-secrets already exists in ${NAMESPACE} with expected ownership; preserving existing credentials."
elif printf '%s' "${SECRET_ERR}" | grep -qi "NotFound"; then
  LAB_PG_PASS="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  PASS_FILE="${TMP_DIR}/POSTGRES_PASSWORD"
  SECRET_FILE="${TMP_DIR}/secret.yaml"
  (
    umask 077
    printf '%s' "${LAB_PG_PASS}" > "${PASS_FILE}"
    kctl create secret generic infrapulse-secrets \
      --namespace "${NAMESPACE}" \
      --from-file="${PASS_FILE}" \
      --dry-run=client -o yaml > "${SECRET_FILE}"
  )
  kctl apply -f "${SECRET_FILE}"
  kctl label secret infrapulse-secrets --namespace "${NAMESPACE}" app.kubernetes.io/part-of=infrapulse --overwrite
  rm -f "${PASS_FILE}" "${SECRET_FILE}"
else
  echo "ERROR: Failed to inspect Secret infrapulse-secrets: ${SECRET_ERR}" >&2
  exit 1
fi

echo "=== Stage 3b: Verify Helm release ownership ==="
HELM_STATUS_ERR=""
if HELM_STATUS_ERR="$(hlm status "${RELEASE_NAME}" --namespace "${NAMESPACE}" -o json 2>&1)"; then
  CHART_OWNER="$(printf '%s' "${HELM_STATUS_ERR}" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("chart", {}).get("metadata", {}).get("name", ""))' 2>/dev/null || true)"
  if [[ -n "${CHART_OWNER}" && "${CHART_OWNER}" != "infrapulse" ]]; then
    echo "ERROR: Pre-existing Helm release '${RELEASE_NAME}' belongs to chart '${CHART_OWNER}', expected 'infrapulse'." >&2
    exit 1
  fi
elif ! printf '%s' "${HELM_STATUS_ERR}" | grep -qi "not found"; then
  echo "ERROR: Failed to inspect Helm release '${RELEASE_NAME}': ${HELM_STATUS_ERR}" >&2
  exit 1
fi

echo "=== Stage 4: Deploy PostgreSQL and persistent storage (app disabled) ==="
HELM_IMG_ARGS=(
  --set "app.image.repository=${APP_REPO}"
  --set "app.image.tag=${APP_TAG}"
  --set "app.image.digest=${APP_DIGEST}"
)

hlm upgrade --install "${RELEASE_NAME}" "${CHART_DIR}" \
  --namespace "${NAMESPACE}" \
  --set "app.enabled=false" \
  "${HELM_IMG_ARGS[@]}"

echo "=== Stage 5: Wait for PostgreSQL StatefulSet readiness ==="
kctl rollout status statefulset/postgres --namespace "${NAMESPACE}" --timeout=120s

echo "=== Stage 6: Verify authenticated PostgreSQL SQL connectivity ==="
# shellcheck disable=SC2016
kctl exec --namespace "${NAMESPACE}" postgres-0 -- \
  sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT 1;"' | grep -qx '1'

echo "=== Stage 7: Check for active migration Jobs and create Alembic migration Job ==="
ACTIVE_MIGRATIONS="$(kctl get jobs --namespace "${NAMESPACE}" -l app.kubernetes.io/component=migration -o json | python3 -c '
import json, sys
items = json.load(sys.stdin).get("items", [])
active = [j["metadata"]["name"] for j in items if j.get("status", {}).get("active", 0) > 0]
print(" ".join(active))
')"
if [[ -n "${ACTIVE_MIGRATIONS}" ]]; then
  echo "ERROR: Concurrent active migration Job(s) detected: ${ACTIVE_MIGRATIONS}" >&2
  exit 1
fi
JOB_NAME="infrapulse-migrate-$(date -u +%Y%m%d%H%M%S)"
JOB_FILE="${TMP_DIR}/migrate-job.yaml"
cat > "${JOB_FILE}" <<EOF
apiVersion: batch/v1
kind: Job
metadata:
  name: ${JOB_NAME}
  namespace: ${NAMESPACE}
  labels:
    app.kubernetes.io/name: infrapulse
    app.kubernetes.io/instance: ${RELEASE_NAME}
    app.kubernetes.io/component: migration
spec:
  backoffLimit: 2
  activeDeadlineSeconds: 180
  template:
    metadata:
      labels:
        app.kubernetes.io/name: infrapulse
        app.kubernetes.io/instance: ${RELEASE_NAME}
        app.kubernetes.io/component: migration
    spec:
      serviceAccountName: infrapulse-app
      automountServiceAccountToken: false
      restartPolicy: OnFailure
      securityContext:
        runAsNonRoot: true
        runAsUser: 10001
        runAsGroup: 10001
        fsGroup: 10001
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: migrate
          image: ${APP_IMAGE_REF}
          imagePullPolicy: IfNotPresent
          command: ["alembic", "upgrade", "head"]
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          envFrom:
            - configMapRef:
                name: infrapulse-config
          env:
            - name: POSTGRES_PASSWORD
              valueFrom:
                secretKeyRef:
                  name: infrapulse-secrets
                  key: POSTGRES_PASSWORD
          resources:
            requests:
              cpu: 100m
              memory: 128Mi
            limits:
              cpu: 500m
              memory: 256Mi
          volumeMounts:
            - name: tmp-dir
              mountPath: /tmp
      volumes:
        - name: tmp-dir
          emptyDir: {}
EOF
kctl apply -f "${JOB_FILE}"

echo "=== Stage 8: Wait for migration Job completion ==="
if ! kctl wait --namespace "${NAMESPACE}" --for=condition=complete "job/${JOB_NAME}" --timeout=180s; then
  kctl logs --namespace "${NAMESPACE}" "job/${JOB_NAME}" || true
  echo "ERROR: Migration job ${JOB_NAME} failed; blocking application rollout." >&2
  exit 1
fi

echo "=== Stage 9: Verify resulting database schema revision matches image Alembic head ==="
# shellcheck disable=SC2016
DB_REV="$(kctl exec --namespace "${NAMESPACE}" postgres-0 -- \
  sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
EXPECTED_HEADS="$(docker run --rm --entrypoint alembic "${APP_IMAGE_REF}" heads | awk '{print $1}')"
HEAD_COUNT="$(printf '%s\n' "${EXPECTED_HEADS}" | grep -c . || true)"
if [[ "${HEAD_COUNT}" -ne 1 ]]; then
  echo "ERROR: Expected exactly 1 Alembic head in ${APP_IMAGE_REF}, found ${HEAD_COUNT}: ${EXPECTED_HEADS}" >&2
  exit 1
fi
if [[ "${DB_REV}" != "${EXPECTED_HEADS}" ]]; then
  echo "ERROR: Database revision '${DB_REV}' != image Alembic head '${EXPECTED_HEADS}'." >&2
  exit 1
fi
echo "Verified database Alembic revision matches image head: ${DB_REV}"

echo "=== Stage 10: Deploy InfraPulse API ==="
hlm upgrade --install "${RELEASE_NAME}" "${CHART_DIR}" \
  --namespace "${NAMESPACE}" \
  --set "app.enabled=true" \
  "${HELM_IMG_ARGS[@]}"

kctl rollout status deployment/infrapulse-app --namespace "${NAMESPACE}" --timeout=120s

echo "=== Stage 11: Verify endpoints and Service ==="
kctl get endpoints infrapulse-app --namespace "${NAMESPACE}"
echo "Staged deployment complete."
