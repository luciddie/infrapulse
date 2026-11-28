#!/usr/bin/env bash
# Mocked unit tests for InfraPulse Stage 13 deploy.sh and rollback.sh.
# Uses image-specific mock state, strict command validation, and explicit release.json assertions.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PASS_COUNT=0
FAIL_COUNT=0

DIGEST_A="sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
DIGEST_B="sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
COMMIT_A="1111111111111111111111111111111111111111"
COMMIT_B="2222222222222222222222222222222222222222"

setup_fixture() {
    TMP_DIR="$(mktemp -d)"
    export DEPLOY_ROOT="${TMP_DIR}/opt"
    export STATE_DIR="${DEPLOY_ROOT}/state"
    export BACKUP_DIR="${DEPLOY_ROOT}/backups"
    export LOCK_DIR="${DEPLOY_ROOT}/locks"
    export LOG_DIR="${DEPLOY_ROOT}/logs"
    export STATE_FILE="${STATE_DIR}/release.json"
    export LOCK_FILE="${LOCK_DIR}/deploy.lock"
    export ENV_FILE="${DEPLOY_ROOT}/.env"
    export COMPOSE_BASE="${DEPLOY_ROOT}/compose.yml"
    export COMPOSE_DEPLOY="${DEPLOY_ROOT}/compose.deploy.yml"
    export COMPOSE_TELEGRAM="${DEPLOY_ROOT}/compose.telegram.yml"
    export HEALTH_DEADLINE_SECS=2
    export PROM_DEADLINE_SECS=2
    export SCHED_DEADLINE_SECS=2
    export MIN_FREE_KB=1000
    export MOCK_STATE="${TMP_DIR}/mock.env"

    mkdir -p "${DEPLOY_ROOT}/scripts/deploy" "${TMP_DIR}/bin"
    cp "${REPO_ROOT}/scripts/deploy/lib.sh" "${DEPLOY_ROOT}/scripts/deploy/"
    cp "${REPO_ROOT}/scripts/deploy/deploy.sh" "${DEPLOY_ROOT}/scripts/deploy/"
    cp "${REPO_ROOT}/scripts/deploy/rollback.sh" "${DEPLOY_ROOT}/scripts/deploy/"
    chmod +x "${DEPLOY_ROOT}/scripts/deploy/"*.sh

    printf 'POSTGRES_PASSWORD=test_only\n' > "${ENV_FILE}"
    touch "${COMPOSE_BASE}" "${COMPOSE_DEPLOY}"

    cat > "${MOCK_STATE}" <<'EOF'
MOCK_PULL_FAIL=0
MOCK_ARCH=linux/amd64
MOCK_CONFIG_BAD=0
MOCK_PG_HEALTH=healthy
MOCK_PROM_MISSING=0
MOCK_MULTI_REV=0
MOCK_DB_REV=rev1
MOCK_IMG_HEAD=rev2
MOCK_PARTIAL_DUMP=0
MOCK_RESTORE_LIST_FAIL=0
MOCK_MIGRATE_FAIL=0
MOCK_UNHEALTHY_DIGEST=""
MOCK_APP_RUNNING=0
MOCK_RUNNING_IMAGE_ID=""
MOCK_ROLLBACK_FAIL=0
MOCK_DF_KB=5000000
MOCK_GH_FAIL_PROV=0
MOCK_GH_FAIL_SBOM=0
MOCK_MIGRATE_COUNT=0
MOCK_BACKUP_COUNT=0
MOCK_PS_FAIL=0
MOCK_MULTI_APP=0
MOCK_INSPECT_FAIL=0
MOCK_LOCAL_IMAGE_ID=""
MOCK_LOCAL_INSPECT_FAIL=0
MOCK_LOCAL_IMAGE_EMPTY=0
EOF

    cat > "${TMP_DIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
source "${MOCK_STATE}"
[[ "${MOCK_GH_FAIL_PROV}" == "1" ]] && [[ "$*" == *"slsa.dev/provenance/v1"* ]] && exit 1
if [[ "$*" == *"slsa.dev/provenance/v1"* ]]; then
    if [[ "$*" == *"bbbbbbbb"* ]]; then
        c="2222222222222222222222222222222222222222"
    else
        c="1111111111111111111111111111111111111111"
    fi
    printf '[{"verificationResult":{"statement":{"predicate":{"buildDefinition":{"resolvedDependencies":[{"digest":{"gitCommit":"%s"}}]}}}}}]\n' "$c"
    exit 0
elif [[ "$*" == *"spdx.dev/Document"* ]]; then
    [[ "${MOCK_GH_FAIL_SBOM}" == "1" ]] && exit 1
    echo '[]'
    exit 0
fi
exit 99
EOF
    chmod +x "${TMP_DIR}/bin/gh"

    cat > "${TMP_DIR}/bin/df" <<'EOF'
#!/usr/bin/env bash
source "${MOCK_STATE}"
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/sda1 10000000 5000000 ${MOCK_DF_KB} 50% /"
EOF
    chmod +x "${TMP_DIR}/bin/df"

    cat > "${TMP_DIR}/bin/docker" <<'EOF'
#!/usr/bin/env bash
source "${MOCK_STATE}"
cmd="${1:-}"
shift || true

is_target_healthy() {
    if [[ -n "${MOCK_UNHEALTHY_DIGEST}" ]] && [[ "${MOCK_RUNNING_IMAGE_ID}" == *"${MOCK_UNHEALTHY_DIGEST}"* ]]; then
        echo "unhealthy"
    else
        echo "healthy"
    fi
}

case "${cmd}" in
    pull)
        [[ "${MOCK_PULL_FAIL}" == "1" ]] && exit 1
        exit 0
        ;;
    inspect)
        fmt=""
        target=""
        while [[ $# -gt 0 ]]; do
            case "$1" in
                --format=*) fmt="${1#--format=}"; shift ;;
                --format) fmt="$2"; shift 2 ;;
                *) target="$1"; shift ;;
            esac
        done
        if [[ "${fmt}" == *"Os"* ]]; then
            echo "${MOCK_ARCH}"
        elif [[ "${fmt}" == *"Health"* ]]; then
            if [[ "${target}" == "pg-cid" ]]; then echo "${MOCK_PG_HEALTH}"; else is_target_healthy; fi
        elif [[ "${fmt}" == *"Status"* ]]; then
            [[ "${MOCK_APP_RUNNING}" == "1" ]] && echo "running" || echo "exited"
        elif [[ "${fmt}" == *"Image"* ]]; then
            [[ "${MOCK_INSPECT_FAIL}" == "1" ]] && exit 1
            echo "${MOCK_RUNNING_IMAGE_ID}"
        elif [[ "${fmt}" == *"Id"* ]]; then
            [[ "${MOCK_LOCAL_INSPECT_FAIL}" == "1" ]] && exit 1
            [[ "${MOCK_LOCAL_IMAGE_EMPTY}" == "1" ]] && exit 0
            if [[ -n "${MOCK_LOCAL_IMAGE_ID}" ]]; then
                echo "${MOCK_LOCAL_IMAGE_ID}"
            else
                echo "sha256:img-${target#*@}"
            fi
        else
            exit 0
        fi
        exit 0
        ;;
    compose)
        while [[ $# -gt 0 ]]; do
            case "$1" in
                --project-name|--env-file|-f) shift 2 ;;
                *) break ;;
            esac
        done
        sub="${1:-}"; shift || true
        case "${sub}" in
            config)
                if [[ "$*" == *"--format json"* ]]; then
                    if [[ "${MOCK_CONFIG_BAD}" == "1" ]]; then
                        echo '{"services":{"app":{"build":".","image":"bad"},"migrate":{"image":"bad"}}}'
                    else
                        ref="ghcr.io/luciddie/infrapulse@${INFRAPULSE_DIGEST}"
                        echo "{\"services\":{\"app\":{\"image\":\"${ref}\"},\"migrate\":{\"image\":\"${ref}\"}}}"
                    fi
                fi
                exit 0
                ;;
            ps)
                svc="${3:-${2:-}}"
                if [[ "${svc}" == "postgres" ]]; then echo "pg-cid";
                elif [[ "${svc}" == "prometheus" ]]; then [[ "${MOCK_PROM_MISSING}" == "1" ]] && true || echo "prom-cid";
                elif [[ "${svc}" == "app" ]]; then
                    [[ "${MOCK_PS_FAIL}" == "1" ]] && exit 1
                    if [[ "${MOCK_MULTI_APP}" == "1" ]]; then
                        printf 'app-cid-1\napp-cid-2\n'
                    elif [[ "${MOCK_APP_RUNNING}" == "1" ]]; then
                        echo "app-cid"
                    fi
                fi
                exit 0
                ;;
            up)
                if [[ "$*" == *"app"* ]]; then
                    if [[ "${MOCK_ROLLBACK_FAIL}" == "1" ]] && [[ "${INFRAPULSE_DIGEST}" == *"aaaa"* ]]; then
                        exit 1
                    fi
                    sed -i 's/MOCK_APP_RUNNING=.*/MOCK_APP_RUNNING=1/' "${MOCK_STATE}"
                    sed -i "s|MOCK_RUNNING_IMAGE_ID=.*|MOCK_RUNNING_IMAGE_ID=sha256:img-${INFRAPULSE_DIGEST}|" "${MOCK_STATE}"
                fi
                exit 0
                ;;
            stop)
                sed -i 's/MOCK_APP_RUNNING=.*/MOCK_APP_RUNNING=0/' "${MOCK_STATE}"
                exit 0
                ;;
            exec)
                if [[ "$*" == *"pg_dump"* ]]; then
                    MOCK_BACKUP_COUNT=$(( MOCK_BACKUP_COUNT + 1 ))
                    sed -i "s/MOCK_BACKUP_COUNT=.*/MOCK_BACKUP_COUNT=${MOCK_BACKUP_COUNT}/" "${MOCK_STATE}"
                    if [[ "${MOCK_PARTIAL_DUMP}" == "1" ]]; then
                        echo "PGDMP-PARTIAL-CORRUPT"
                        exit 1
                    fi
                    echo "PGDMP-MOCK-BINARY"
                    exit 0
                elif [[ "$*" == *"pg_restore"* ]]; then
                    [[ "${MOCK_RESTORE_LIST_FAIL}" == "1" ]] && exit 1
                    echo "TABLE devices"
                    exit 0
                elif [[ "$*" == *"urlopen"* ]]; then
                    [[ "$(is_target_healthy)" == "healthy" ]] && exit 0 || exit 1
                fi
                exit 99
                ;;
            run)
                if [[ "$*" == *"heads"* ]]; then
                    echo "${MOCK_IMG_HEAD} (head)"
                    exit 0
                elif [[ "$*" == *"alembic_version"* ]]; then
                    [[ "${MOCK_MULTI_REV}" == "1" ]] && exit 1
                    echo "${MOCK_DB_REV}"
                    exit 0
                elif [[ "$*" == *"migrate"* ]]; then
                    MOCK_MIGRATE_COUNT=$(( MOCK_MIGRATE_COUNT + 1 ))
                    sed -i "s/MOCK_MIGRATE_COUNT=.*/MOCK_MIGRATE_COUNT=${MOCK_MIGRATE_COUNT}/" "${MOCK_STATE}"
                    [[ "${MOCK_MIGRATE_FAIL}" == "1" ]] && exit 1
                    sed -i "s/MOCK_DB_REV=.*/MOCK_DB_REV=${MOCK_IMG_HEAD}/" "${MOCK_STATE}"
                    exit 0
                fi
                exit 99
                ;;
            *)
                exit 99
                ;;
        esac
        ;;
    *)
        exit 99
        ;;
esac
EOF
    chmod +x "${TMP_DIR}/bin/docker"
    OLD_PATH="${PATH}"
    export PATH="${TMP_DIR}/bin:${PATH}"
}

teardown_fixture() {
    export PATH="${OLD_PATH}"
    rm -rf "${TMP_DIR}"
}

assert_pass() {
    local name="$1"; shift
    if "$@"; then
        echo "PASS: ${name}"
        PASS_COUNT=$(( PASS_COUNT + 1 ))
    else
        echo "FAIL: ${name}" >&2
        FAIL_COUNT=$(( FAIL_COUNT + 1 ))
    fi
}

assert_fail() {
    local name="$1"; shift
    if "$@"; then
        echo "FAIL (expected non-zero): ${name}" >&2
        FAIL_COUNT=$(( FAIL_COUNT + 1 ))
    else
        echo "PASS (rejected as expected): ${name}"
        PASS_COUNT=$(( PASS_COUNT + 1 ))
    fi
}

assert_eq() {
    local name="$1" actual="$2" expected="$3"
    if [[ "${actual}" == "${expected}" ]]; then
        echo "PASS: ${name} (${actual})"
        PASS_COUNT=$(( PASS_COUNT + 1 ))
    else
        echo "FAIL: ${name}: got '${actual}', expected '${expected}'" >&2
        FAIL_COUNT=$(( FAIL_COUNT + 1 ))
    fi
}

state_get() {
    python3 -c "import json; d=json.load(open('${STATE_FILE}')); print(d$1)"
}

load_mock_state() {
    # shellcheck disable=SC1090
    source "${MOCK_STATE}"
}

# 1. Invalid digest & missing config & disk & pull & arch & compose config
setup_fixture
assert_fail "invalid digest rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "latest"
teardown_fixture

setup_fixture
rm -f "${ENV_FILE}"
assert_fail "missing .env rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

setup_fixture
sed -i 's/MOCK_DF_KB=.*/MOCK_DF_KB=100/' "${MOCK_STATE}"
assert_fail "insufficient disk space rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

setup_fixture
sed -i 's/MOCK_PULL_FAIL=.*/MOCK_PULL_FAIL=1/' "${MOCK_STATE}"
assert_fail "pull failure rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

setup_fixture
sed -i 's|MOCK_ARCH=.*|MOCK_ARCH=linux/arm64|' "${MOCK_STATE}"
assert_fail "arm64 architecture rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

setup_fixture
sed -i 's/MOCK_CONFIG_BAD=.*/MOCK_CONFIG_BAD=1/' "${MOCK_STATE}"
assert_fail "compose config with build: rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

# 2. Provenance failure with valid SBOM & SBOM failure with valid provenance
setup_fixture
sed -i 's/MOCK_GH_FAIL_PROV=.*/MOCK_GH_FAIL_PROV=1/' "${MOCK_STATE}"
assert_fail "provenance failure blocks deploy" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

setup_fixture
sed -i 's/MOCK_GH_FAIL_SBOM=.*/MOCK_GH_FAIL_SBOM=1/' "${MOCK_STATE}"
assert_fail "sbom failure blocks deploy" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

# 3. Partial pg_dump failure prevents migration
setup_fixture
sed -i 's/MOCK_PARTIAL_DUMP=.*/MOCK_PARTIAL_DUMP=1/' "${MOCK_STATE}"
assert_fail "partial pg_dump failure rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
load_mock_state
assert_eq "migration did not run after partial pg_dump" "${MOCK_MIGRATE_COUNT}" "0"
assert_eq "state phase is recovery_required" "$(state_get "['active_attempt']['phase']")" "recovery_required"
teardown_fixture

# 4. Multiple Alembic revision rows rejected
setup_fixture
sed -i 's/MOCK_MULTI_REV=.*/MOCK_MULTI_REV=1/' "${MOCK_STATE}"
assert_fail "multiple alembic rows rejected" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

# 5. Missing Prometheus rejected
setup_fixture
sed -i 's/MOCK_PROM_MISSING=.*/MOCK_PROM_MISSING=1/' "${MOCK_STATE}"
assert_fail "missing prometheus fails validation" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
teardown_fixture

# 6. First deployment + idempotent repeat (no extra migration/backup) + upgrade
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=uninitialized/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "first deployment succeeds" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
load_mock_state
assert_eq "first deploy ran 1 migration" "${MOCK_MIGRATE_COUNT}" "1"
assert_eq "first deploy ran 1 backup" "${MOCK_BACKUP_COUNT}" "1"
assert_pass "repeated deployment is idempotent" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
load_mock_state
assert_eq "idempotent repeat ran 0 extra migrations" "${MOCK_MIGRATE_COUNT}" "1"
assert_eq "idempotent repeat ran 0 extra backups" "${MOCK_BACKUP_COUNT}" "1"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev2/' "${MOCK_STATE}"
assert_pass "upgrade deployment succeeds" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
assert_eq "last_successful_release is B" "$(state_get "['last_successful_release']['digest']")" "${DIGEST_B}"
assert_eq "previous_successful_image is A" "$(state_get "['previous_successful_image']['digest']")" "${DIGEST_A}"
teardown_fixture

# 7. Successful automatic rollback to healthy A when B is unhealthy (exits non-zero)
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "baseline A succeeds" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
sed -i "s/MOCK_UNHEALTHY_DIGEST=.*/MOCK_UNHEALTHY_DIGEST=bbbbbbbb/" "${MOCK_STATE}"
assert_fail "unhealthy B fails deploy despite rollback" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}"
assert_eq "rollback_result is succeeded" "$(state_get "['active_attempt']['rollback_result']")" "succeeded"
assert_eq "currently_running_image restored to A" "$(state_get "['currently_running_image']['digest']")" "${DIGEST_A}"
assert_eq "last_successful_release preserved as A" "$(state_get "['last_successful_release']['digest']")" "${DIGEST_A}"
teardown_fixture

# 8. Blocked rollback on changed schema leaves app stopped and recovery_required
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "baseline A for schema-change block" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev2/' "${MOCK_STATE}"
sed -i "s/MOCK_UNHEALTHY_DIGEST=.*/MOCK_UNHEALTHY_DIGEST=bbbbbbbb/" "${MOCK_STATE}"
assert_fail "schema-changed healthcheck failure blocks rollback" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}"
load_mock_state
assert_eq "no app running after blocked rollback" "${MOCK_APP_RUNNING}" "0"
assert_eq "state is recovery_required" "$(state_get "['active_attempt']['phase']")" "recovery_required"
assert_fail "manual rollback blocked during recovery_required" "${DEPLOY_ROOT}/scripts/deploy/rollback.sh" --digest "${DIGEST_A}"
teardown_fixture

# 9. Failed rollback leaves app stopped and recovery_required
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "baseline A for failed rollback" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
sed -i "s/MOCK_UNHEALTHY_DIGEST=.*/MOCK_UNHEALTHY_DIGEST=bbbbbbbb/" "${MOCK_STATE}"
sed -i 's/MOCK_ROLLBACK_FAIL=.*/MOCK_ROLLBACK_FAIL=1/' "${MOCK_STATE}"
assert_fail "failed rollback exits non-zero" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}"
load_mock_state
assert_eq "no app running after failed rollback" "${MOCK_APP_RUNNING}" "0"
assert_eq "rollback_result is failed" "$(state_get "['active_attempt']['rollback_result']")" "failed"
assert_eq "phase is recovery_required" "$(state_get "['active_attempt']['phase']")" "recovery_required"
teardown_fixture

# 10. Interrupted migration blocks both deploy.sh and rollback.sh
setup_fixture
mkdir -p "${STATE_DIR}"
printf '{"active_attempt":{"phase":"migration_started","result":"interrupted"}}\n' > "${STATE_FILE}"
assert_fail "interrupted migration blocks deploy.sh" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
assert_fail "interrupted migration blocks rollback.sh" "${DEPLOY_ROOT}/scripts/deploy/rollback.sh" --digest "${DIGEST_A}"
teardown_fixture

# 11. Lock contention does not modify existing attempt journal
setup_fixture
mkdir -p "${STATE_DIR}" "${LOCK_DIR}"
printf '{"active_attempt":{"attempt_id":"keep-me","phase":"migration_started","result":"in_progress"}}\n' > "${STATE_FILE}"
(
    exec 9>"${LOCK_FILE}"
    flock -x 9
    sleep 2
) &
LOCK_PID=$!
sleep 0.3
assert_fail "concurrent deploy blocked by flock" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}"
assert_eq "flock contention did not alter release.json" "$(state_get "['active_attempt']['attempt_id']")" "keep-me"
wait "${LOCK_PID}"
teardown_fixture

# 12. Regression: A -> B -> manual rollback A -> failed B must auto-rollback to A (not B)
# Also verifies manual rollback preserves release history (L), and repeated auto-rollback after auto-rollback (E)
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "regression setup: deploy A" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
assert_pass "regression setup: upgrade to B" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
assert_pass "regression setup: manual rollback to A" "${DEPLOY_ROOT}/scripts/deploy/rollback.sh" --digest "${DIGEST_A}"
assert_eq "manual rollback sets currently_running_image to A" "$(state_get "['currently_running_image']['digest']")" "${DIGEST_A}"
assert_eq "manual rollback preserves last_successful_release as B" "$(state_get "['last_successful_release']['digest']")" "${DIGEST_B}"
assert_eq "manual rollback preserves previous_successful_image as A" "$(state_get "['previous_successful_image']['digest']")" "${DIGEST_A}"
sed -i "s/MOCK_UNHEALTHY_DIGEST=.*/MOCK_UNHEALTHY_DIGEST=bbbbbbbb/" "${MOCK_STATE}"
assert_fail "failed B after manual rollback to A exits non-zero" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
load_mock_state
assert_eq "auto-rollback selected A instead of B (running image)" "${MOCK_RUNNING_IMAGE_ID}" "sha256:img-${DIGEST_A}"
assert_eq "auto-rollback journal currently_running_image is A" "$(state_get "['currently_running_image']['digest']")" "${DIGEST_A}"
assert_eq "auto-rollback result is succeeded" "$(state_get "['active_attempt']['rollback_result']")" "succeeded"
assert_fail "second failed B after previous auto-rollback still selects A" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
load_mock_state
assert_eq "second auto-rollback keeps running image A" "${MOCK_RUNNING_IMAGE_ID}" "sha256:img-${DIGEST_A}"
teardown_fixture

# 13. Regression: Journal/container mismatch & missing currently_running_image fail closed (F, G, K)
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "baseline A for state mismatch test" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
sed -i "s|MOCK_RUNNING_IMAGE_ID=.*|MOCK_RUNNING_IMAGE_ID=sha256:img-${DIGEST_B}|" "${MOCK_STATE}"
assert_fail "state mismatch blocks upgrade deploy" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
assert_fail "state mismatch blocks idempotent same-digest deploy" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
load_mock_state
assert_eq "no migration ran on state mismatch" "${MOCK_MIGRATE_COUNT}" "1"
python3 -c "import json; p='${STATE_FILE}'; d=json.load(open(p)); d['currently_running_image']={}; json.dump(d, open(p,'w'))"
assert_fail "missing currently_running_image with running app fails closed" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
teardown_fixture

# 14. Regression: Fresh deploy failure with no prior running release does not attempt unsafe rollback (H)
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
sed -i "s/MOCK_UNHEALTHY_DIGEST=.*/MOCK_UNHEALTHY_DIGEST=aaaaaaaa/" "${MOCK_STATE}"
assert_fail "fresh deploy failure with no prior release exits non-zero" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
load_mock_state
assert_eq "no app running after fresh deploy failure" "${MOCK_APP_RUNNING}" "0"
assert_eq "fresh deploy failure enters recovery_required" "$(state_get "['active_attempt']['phase']")" "recovery_required"
teardown_fixture

# 15. Regression: Preflight Docker/Compose query & inspect failures fail closed
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "baseline A for preflight failure tests" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
sed -i 's/MOCK_PS_FAIL=.*/MOCK_PS_FAIL=1/' "${MOCK_STATE}"
assert_fail "compose ps failure aborts deployment before state mutation" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
sed -i 's/MOCK_PS_FAIL=.*/MOCK_PS_FAIL=0/' "${MOCK_STATE}"
sed -i 's/MOCK_MULTI_APP=.*/MOCK_MULTI_APP=1/' "${MOCK_STATE}"
assert_fail "multiple app containers fail closed" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
sed -i 's/MOCK_MULTI_APP=.*/MOCK_MULTI_APP=0/' "${MOCK_STATE}"
sed -i 's/MOCK_INSPECT_FAIL=.*/MOCK_INSPECT_FAIL=1/' "${MOCK_STATE}"
assert_fail "docker inspect failure aborts deployment" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
load_mock_state
assert_eq "no extra migration after preflight failures" "${MOCK_MIGRATE_COUNT}" "1"
teardown_fixture

# 16. Regression: Same-digest idempotency after manual rollback, historical rev mismatch, invalid digest, and digest/ID mismatch
setup_fixture
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "idempotency setup: deploy A (rev1)" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev2/' "${MOCK_STATE}"
assert_pass "idempotency setup: deploy B (rev2)" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
sed -i 's/MOCK_DB_REV=.*/MOCK_DB_REV=rev1/' "${MOCK_STATE}"
sed -i 's/MOCK_IMG_HEAD=.*/MOCK_IMG_HEAD=rev1/' "${MOCK_STATE}"
assert_pass "idempotency setup: manual rollback to A (rev1)" "${DEPLOY_ROOT}/scripts/deploy/rollback.sh" --digest "${DIGEST_A}"
load_mock_state
BKP_BEFORE="${MOCK_BACKUP_COUNT}"
MIG_BEFORE="${MOCK_MIGRATE_COUNT}"
# last_successful_release.alembic_revision is rev2, while running A head & DB rev are rev1
assert_pass "same-digest A after manual rollback succeeds idempotently" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
load_mock_state
assert_eq "idempotent A after manual rollback ran 0 extra backups" "${MOCK_BACKUP_COUNT}" "${BKP_BEFORE}"
assert_eq "idempotent A after manual rollback ran 0 extra migrations" "${MOCK_MIGRATE_COUNT}" "${MIG_BEFORE}"
# Digest/image ID inconsistency, failed local inspect, and empty local image ID fail closed
sed -i "s|MOCK_LOCAL_IMAGE_ID=.*|MOCK_LOCAL_IMAGE_ID=sha256:img-mismatch|" "${MOCK_STATE}"
assert_fail "digest and local image ID inconsistency fails closed" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
sed -i "s|MOCK_LOCAL_IMAGE_ID=.*|MOCK_LOCAL_IMAGE_ID=|" "${MOCK_STATE}"
sed -i "s/MOCK_LOCAL_INSPECT_FAIL=.*/MOCK_LOCAL_INSPECT_FAIL=1/" "${MOCK_STATE}"
assert_fail "failed local image ID inspect during idempotency fails closed" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
sed -i "s/MOCK_LOCAL_INSPECT_FAIL=.*/MOCK_LOCAL_INSPECT_FAIL=0/" "${MOCK_STATE}"
sed -i "s/MOCK_LOCAL_IMAGE_EMPTY=.*/MOCK_LOCAL_IMAGE_EMPTY=1/" "${MOCK_STATE}"
assert_fail "empty local image ID during idempotency fails closed" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_A}" --commit "${COMMIT_A}"
sed -i "s/MOCK_LOCAL_IMAGE_EMPTY=.*/MOCK_LOCAL_IMAGE_EMPTY=0/" "${MOCK_STATE}"
load_mock_state
assert_eq "no extra backups on idempotency inspect failures" "${MOCK_BACKUP_COUNT}" "${BKP_BEFORE}"
assert_eq "no extra migrations on idempotency inspect failures" "${MOCK_MIGRATE_COUNT}" "${MIG_BEFORE}"
# Invalid journal digest fails closed
python3 -c "import json; p='${STATE_FILE}'; d=json.load(open(p)); d['currently_running_image']['digest']='invalid-digest'; json.dump(d, open(p,'w'))"
assert_fail "invalid journal currently_running_image.digest fails closed" "${DEPLOY_ROOT}/scripts/deploy/deploy.sh" --digest "${DIGEST_B}" --commit "${COMMIT_B}"
teardown_fixture

echo "UNIT_TESTS_SUMMARY: PASS=${PASS_COUNT} FAIL=${FAIL_COUNT}"
[[ "${FAIL_COUNT}" -eq 0 ]]
