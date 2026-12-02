#!/usr/bin/env bash
set -euo pipefail
image="${1:-infrapulse-frontend:obsidian-test}"
suffix=$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')
net="infrapulse-ui-test-$suffix"
net_id=""
ui_id=""
backend_id=""
cleanup(){
 if [ -n "$ui_id" ]; then docker rm -f "$ui_id" >/dev/null || true; fi
 if [ -n "$backend_id" ]; then docker rm -f "$backend_id" >/dev/null || true; fi
 if [ -n "$net_id" ]; then docker network rm "$net_id" >/dev/null || true; fi
}
trap cleanup EXIT
net_id=$(docker network create --internal --label infrapulse.test=frontend "$net")
backend_id=$(docker run -d --name "infrapulse-ui-fixture-$suffix" --network "$net" --network-alias app --memory 96m --cap-drop ALL --security-opt no-new-privileges --entrypoint node node:22-bookworm@sha256:7c400d78797d8cbe3f6bb21d2227b86af4cd24b0014cc9f62ff989cc16de988e -e 'require("http").createServer((req,res)=>{res.setHeader("Content-Type","application/json");if(req.url==="/ready")return res.end(JSON.stringify({status:"ready"}));if(req.headers["x-api-key"]!=="fixture-key"){res.statusCode=401;return res.end("{}")}res.end(JSON.stringify({total:1,devices:[{ip_address:"192.0.2.17"}]}))}).listen(8000,"0.0.0.0")')
ui_id=$(docker run -d --name "infrapulse-ui-test-$suffix" --network "$net" --read-only --tmpfs /tmp:rw,noexec,nosuid,size=32m,uid=101,gid=101,mode=0700 --cap-drop ALL --security-opt no-new-privileges --memory 96m "$image")
for i in $(seq 1 20); do
 if docker exec "$ui_id" wget -q -O /dev/null http://127.0.0.1:8080/ui-health; then break; fi
 sleep 1
done
docker exec "$ui_id" sh -ec 'test "$(id -u)" = 101; wget -q -O - http://127.0.0.1:8080/ | grep -q InfraPulse; wget -q -O - http://127.0.0.1:8080/ready | grep -q ready; wget -q -O - --header="X-API-Key: fixture-key" http://127.0.0.1:8080/api/devices | grep -q 192.0.2.17; if wget -q -O /dev/null http://127.0.0.1:8080/api/devices; then exit 1; fi; if touch /usr/share/nginx/html/test-write 2>/dev/null; then exit 1; fi; echo UI_CONTAINER_PROXY_SECURITY_OK'
test "$(docker inspect --format '{{.HostConfig.ReadonlyRootfs}}' "$ui_id")" = true
docker stop "$backend_id" >/dev/null
docker exec "$ui_id" sh -ec 'wget -q -O /dev/null http://127.0.0.1:8080/ui-health; if wget -q -O /dev/null -T 8 http://127.0.0.1:8080/ready; then exit 1; fi; echo BACKEND_OUTAGE_HANDLED'
echo FRONTEND_SMOKE_PASSED
