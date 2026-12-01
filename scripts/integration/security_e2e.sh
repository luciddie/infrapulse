#!/usr/bin/env bash
# CI-only disposable Compose project. No host ports or external network.
set -euo pipefail
: "${GITHUB_ACTIONS:?CI-only integration script}"
[[ "$GITHUB_ACTIONS" == true ]]
cd "$(dirname "$0")/../.."
project="infrapulse-security-ci-${GITHUB_RUN_ID:?}-${GITHUB_RUN_ATTEMPT:?}"
[[ "$project" =~ ^infrapulse-security-ci-[0-9]+-[0-9]+$ ]]
[[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$project")" ]]
[[ -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$project")" ]]
[[ -z "$(docker network ls -q --filter "label=com.docker.compose.project=$project")" ]]
compose=(docker compose --env-file /dev/null -p "$project" -f compose.integration.yml)
export INTEGRATION_MONITORING_ENABLED=false INTEGRATION_API_AUTH_ENABLED=true
export INTEGRATION_NETWORK_POLICY_ENABLED=true INTEGRATION_ALLOWED_NETWORKS=127.0.0.1/32
INTEGRATION_API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export INTEGRATION_API_KEY
cleanup() {
    local rc=$?
    trap - EXIT
    "${compose[@]}" down -v || rc=1
    exit "$rc"
}
trap cleanup EXIT
"${compose[@]}" up -d --no-build app
for attempt in $(seq 1 40); do
    if "${compose[@]}" exec -T app python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready',timeout=2).close()" >/dev/null 2>&1; then
        break
    fi
    if [[ "$attempt" == 40 ]]; then
        echo "Protected app did not become ready" >&2
        exit 1
    fi
    sleep 1
done
"${compose[@]}" exec -T app python - < scripts/integration/security_e2e.py
