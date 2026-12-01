#!/usr/bin/env bash
set -euo pipefail

# End-to-end functional, persistence, outage recovery, and config-rollback tests
# against an isolated Kind cluster.
# Usage: bash k8s/scripts/verify_k8s_stack.sh <kubeconfig> <context> <image_ref> [release_name] [namespace]

KUBECONFIG_PATH="${1:-}"
KUBE_CONTEXT="${2:-}"
APP_IMAGE_REF="${3:-}"
RELEASE_NAME="${4:-infrapulse}"
NAMESPACE="${5:-infrapulse}"

if [[ -z "${KUBECONFIG_PATH}" || -z "${KUBE_CONTEXT}" || -z "${APP_IMAGE_REF}" ]]; then
  echo "ERROR: Usage: $0 <kubeconfig> <context> <image_ref> [release_name] [namespace]" >&2
  exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CHART_DIR="${REPO_ROOT}/charts/infrapulse"

kctl() {
  kubectl --kubeconfig "${KUBECONFIG_PATH}" --context "${KUBE_CONTEXT}" "$@"
}

hlm() {
  helm --kubeconfig "${KUBECONFIG_PATH}" --kube-context "${KUBE_CONTEXT}" "$@"
}

# Use the same single-operator lock as staged deployment.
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
LOCK_DIR="${HOME}/.local/share/infrapulse-k8s"
mkdir -p "${LOCK_DIR}"
chmod 700 "${LOCK_DIR}"
exec 9>"${LOCK_DIR}/${RELEASE_NAME}.deploy.lock"
flock -n 9
[[ "$(kctl get sts postgres -n "${NAMESPACE}" -o jsonpath='{.spec.replicas}')" == 1 ]]
kctl rollout status deployment/infrapulse-app -n "${NAMESPACE}" --timeout=120s
PF_PID=""
DB_OUTAGE=0
ROLLBACK_PENDING=0
WORKING_REV=""
stop_port_forward() {
  if [[ -n "${PF_PID}" ]] && kill -0 "${PF_PID}" 2>/dev/null; then
    kill "${PF_PID}" 2>/dev/null || true
    sleep 0.5
    if kill -0 "${PF_PID}" 2>/dev/null; then
      kill -9 "${PF_PID}" 2>/dev/null || true
    fi
    wait "${PF_PID}" 2>/dev/null || true
  fi
  PF_PID=""
  for _ in $(seq 1 20); do
    if ! ss -ltn | grep -F ':18000 ' >/dev/null; then
      return 0
    fi
    sleep 0.5
  done
  return 1
}
cleanup() {
  local rc=$?
  trap - EXIT INT TERM
  set +e
  stop_port_forward || rc=1
  if [[ "${DB_OUTAGE}" == 1 ]]; then
    echo "Restoring lab PostgreSQL after interrupted test." >&2
    kctl scale statefulset/postgres -n "${NAMESPACE}" --replicas=1 &&
      kctl rollout status statefulset/postgres -n "${NAMESPACE}" --timeout=120s &&
      kctl rollout status deployment/infrapulse-app -n "${NAMESPACE}" --timeout=120s || rc=1
  fi
  if [[ "${ROLLBACK_PENDING}" == 1 ]]; then
    echo "Restoring Helm revision ${WORKING_REV} after interrupted test." >&2
    hlm rollback "${RELEASE_NAME}" "${WORKING_REV}" --namespace "${NAMESPACE}" --timeout 120s &&
      kctl rollout status deployment/infrapulse-app -n "${NAMESPACE}" --timeout=120s || rc=1
  fi
  exit "${rc}"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
curl() { command curl --connect-timeout 3 --max-time 12 "$@"; }

start_port_forward() {
  stop_port_forward
  if ss -ltn | grep -F ':18000 ' >/dev/null; then
    echo "ERROR: Loopback port 18000 is already in use." >&2
    return 1
  fi
  kubectl --kubeconfig "${KUBECONFIG_PATH}" --context "${KUBE_CONTEXT}" \
    port-forward -n "${NAMESPACE}" svc/infrapulse-app 18000:8000 --address 127.0.0.1 >/tmp/infrapulse-k8s-pf.log 2>&1 &
  PF_PID=$!
  for _ in $(seq 1 20); do
    if curl -fsS http://127.0.0.1:18000/health >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "ERROR: port-forward failed to become ready." >&2
  return 1
}

echo "=== 1. Verify /health, /ready, /metrics, /docs, /openapi.json ==="
start_port_forward
curl -fsS http://127.0.0.1:18000/health | grep -F '"healthy"'
curl -fsS http://127.0.0.1:18000/ready | grep -F '"connected"'
curl -fsS http://127.0.0.1:18000/metrics | grep -F 'infrapulse_'
curl -fsS -o /dev/null -w '%{http_code}' http://127.0.0.1:18000/docs | grep -x '200'
curl -fsS http://127.0.0.1:18000/openapi.json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert "openapi" in d and "paths" in d'
echo "HTTP endpoints verified on 127.0.0.1:18000."

echo "=== 2. Create fictional disposable device (192.0.2.17) ==="
kctl exec -n "${NAMESPACE}" deployment/infrapulse-app -- python3 -c '
from app.database import SessionLocal
from app.repositories.devices import upsert_device
with SessionLocal() as db:
    dev = upsert_device(db, {"ip": "192.0.2.17", "hostname": "k8s-lab-router", "vendor": "LabTest"})
    db.commit()
    print(f"device_id={dev.id} ip={dev.ip_address}")
'
DEVICE_ID="$(curl -fsS http://127.0.0.1:18000/api/devices | python3 -c 'import json,sys; items=json.load(sys.stdin)["devices"]; print(next(d["id"] for d in items if d["ip_address"]=="192.0.2.17"))')"
echo "Verified device_id=${DEVICE_ID} via GET /api/devices"

APP_UID_BEFORE="$(kctl get pod -n "${NAMESPACE}" -l app.kubernetes.io/component=api -o jsonpath='{.items[0].metadata.uid}')"
PG_UID_BEFORE="$(kctl get pod -n "${NAMESPACE}" postgres-0 -o jsonpath='{.metadata.uid}')"
PVC_UID_BEFORE="$(kctl get pvc -n "${NAMESPACE}" postgres-data-postgres-0 -o jsonpath='{.metadata.uid}')"
PV_NAME_BEFORE="$(kctl get pvc -n "${NAMESPACE}" postgres-data-postgres-0 -o jsonpath='{.spec.volumeName}')"
# shellcheck disable=SC2016
DB_REV_BEFORE="$(kctl exec -n "${NAMESPACE}" postgres-0 -- sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
echo "Baseline IDs: app_uid=${APP_UID_BEFORE} pg_uid=${PG_UID_BEFORE} pvc_uid=${PVC_UID_BEFORE} pv=${PV_NAME_BEFORE} db_rev=${DB_REV_BEFORE}"

echo "=== 3. Test Application Pod deletion and self-healing ==="
stop_port_forward
kctl delete pod -n "${NAMESPACE}" -l app.kubernetes.io/component=api --wait=true
kctl rollout status deployment/infrapulse-app -n "${NAMESPACE}" --timeout=120s
APP_UID_AFTER="$(kctl get pod -n "${NAMESPACE}" -l app.kubernetes.io/component=api -o jsonpath='{.items[0].metadata.uid}')"
[[ "${APP_UID_AFTER}" != "${APP_UID_BEFORE}" ]]
echo "App Pod replaced cleanly: ${APP_UID_BEFORE} -> ${APP_UID_AFTER}"
start_port_forward
curl -fsS http://127.0.0.1:18000/api/devices | grep -F '192.0.2.17'

echo "=== 4. Test PostgreSQL Pod replacement and PVC data persistence ==="
stop_port_forward
kctl delete pod -n "${NAMESPACE}" postgres-0 --wait=true
kctl rollout status statefulset/postgres -n "${NAMESPACE}" --timeout=120s
PG_UID_AFTER="$(kctl get pod -n "${NAMESPACE}" postgres-0 -o jsonpath='{.metadata.uid}')"
PVC_UID_AFTER="$(kctl get pvc -n "${NAMESPACE}" postgres-data-postgres-0 -o jsonpath='{.metadata.uid}')"
PV_NAME_AFTER="$(kctl get pvc -n "${NAMESPACE}" postgres-data-postgres-0 -o jsonpath='{.spec.volumeName}')"
# shellcheck disable=SC2016
DB_REV_AFTER="$(kctl exec -n "${NAMESPACE}" postgres-0 -- sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version;"' | tr -d '[:space:]')"
[[ "${PG_UID_AFTER}" != "${PG_UID_BEFORE}" ]]
[[ "${PVC_UID_AFTER}" == "${PVC_UID_BEFORE}" ]]
[[ "${PV_NAME_AFTER}" == "${PV_NAME_BEFORE}" ]]
[[ "${DB_REV_AFTER}" == "${DB_REV_BEFORE}" ]]
echo "Postgres Pod replaced cleanly (${PG_UID_BEFORE} -> ${PG_UID_AFTER}); PVC/PV/revision preserved."
start_port_forward
curl -fsS http://127.0.0.1:18000/ready | grep -F '"connected"'
curl -fsS http://127.0.0.1:18000/api/devices | grep -F '192.0.2.17'

echo "=== 5. Test controlled DB outage and readiness recovery ==="
RESTARTS_BEFORE="$(kctl get pod -n "${NAMESPACE}" -l app.kubernetes.io/component=api -o jsonpath='{.items[0].status.containerStatuses[0].restartCount}')"
DB_OUTAGE=1
kctl scale statefulset/postgres -n "${NAMESPACE}" --current-replicas=1 --replicas=0
CODE=""
for _ in $(seq 1 30); do
  CODE="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18000/ready || true)"
  if [[ "${CODE}" == "503" ]]; then
    break
  fi
  sleep 2
done
[[ "${CODE}" == "503" ]]
curl -fsS http://127.0.0.1:18000/health | grep -F '"healthy"'
ENDPOINTS_DURING_OUTAGE="non-empty"
for _ in $(seq 1 25); do
  ENDPOINTS_DURING_OUTAGE="$(kctl get endpointslices -n "${NAMESPACE}" -l kubernetes.io/service-name=infrapulse-app -o jsonpath='{.items[0].endpoints[?(@.conditions.ready==true)].addresses[*]}')"
  if [[ -z "${ENDPOINTS_DURING_OUTAGE}" ]]; then
    break
  fi
  sleep 2
done
[[ -z "${ENDPOINTS_DURING_OUTAGE}" ]]
RESTARTS_DURING="$(kctl get pod -n "${NAMESPACE}" -l app.kubernetes.io/component=api -o jsonpath='{.items[0].status.containerStatuses[0].restartCount}')"
[[ "${RESTARTS_DURING}" == "${RESTARTS_BEFORE}" ]]
echo "Outage verified: /ready=503, /health=200, Ready endpoints empty, restarts=${RESTARTS_DURING}."

kctl scale statefulset/postgres -n "${NAMESPACE}" --replicas=1
kctl rollout status statefulset/postgres -n "${NAMESPACE}" --timeout=120s
kctl rollout status deployment/infrapulse-app -n "${NAMESPACE}" --timeout=120s
DB_OUTAGE=0
start_port_forward
curl -fsS http://127.0.0.1:18000/ready | grep -F '"connected"'
curl -fsS http://127.0.0.1:18000/api/devices | grep -F '192.0.2.17'
echo "Database outage recovery verified."

echo "=== 6. Test controlled config failure rollout and Helm rollback ==="
stop_port_forward
WORKING_REV="$(hlm status "${RELEASE_NAME}" -n "${NAMESPACE}" -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
ROLLBACK_PENDING=1
hlm upgrade "${RELEASE_NAME}" "${CHART_DIR}" \
  --namespace "${NAMESPACE}" \
  --reuse-values \
  --set "app.config.dbHost=invalid-db-host"
if kctl rollout status deployment/infrapulse-app -n "${NAMESPACE}" --timeout=35s; then
  echo "ERROR: Expected rollout with invalid dbHost to fail readiness." >&2
  exit 1
fi
echo "Injected config failure blocked rollout as expected; rolling back to revision ${WORKING_REV}..."
hlm rollback "${RELEASE_NAME}" "${WORKING_REV}" --namespace "${NAMESPACE}" --timeout 120s
kctl rollout status deployment/infrapulse-app -n "${NAMESPACE}" --timeout=120s
ROLLBACK_PENDING=0
start_port_forward
curl -fsS http://127.0.0.1:18000/health | grep -F '"healthy"'
curl -fsS http://127.0.0.1:18000/ready | grep -F '"connected"'
curl -fsS http://127.0.0.1:18000/api/devices | grep -F '192.0.2.17'
echo "All Kind functional, persistence, outage, and config rollback checks passed."
