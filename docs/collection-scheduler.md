# Collection scheduler

Disabled by default. Only enable against equipment you administer. The scheduler uses a single sequential worker and explicit inventory UUID/IP profiles; it never discovers targets automatically. Configure API authentication and network policy before enabling.

## Private environment

Create a private file outside version control (for example `secrets/collection.env`). Example only; replace fixture UUID, addresses and credential placeholders with authorized lab values. Use a /32 allowlist per target where possible.

```dotenv
COLLECTION_PROFILES_JSON='{"enabled":true,"targets":[{"device_uid":"12345678-1234-4234-8234-123456789abc","expected_ip":"192.0.2.10","collector":"snmp","secret_ref":"INFRAPULSE_COLLECTION_SECRET_LAB","interval_seconds":300,"include_counters":true}]}'
INFRAPULSE_COLLECTION_SECRET_LAB='{"enabled":true,"allowed_networks":["192.0.2.10/32"],"username":"REPLACE","auth_key":"REPLACE_AUTH","priv_key":"REPLACE_PRIV"}'
```

For RouterOS use collector `routeros` and secret JSON containing enabled, allowed_networks, username, password and optional ca_file (must exist inside the runtime). TLS verification remains mandatory. Secrets are process environment values; restrict access to host/container metadata, do not print rendered Compose configuration or commit credentials. Restart to reload. Existing global network policy still applies.

## Compose lab

Set COLLECTION_ENV_FILE to the private file path in the invoking shell. Set API_AUTH_ENABLED=true, API_KEY, NETWORK_POLICY_ENABLED=true and ALLOWED_NETWORKS in the base Compose environment; the scheduler rejects startup without both controls. Build and recreate only in the dedicated lab:

```sh
docker compose -f compose.yml -f compose.collection.yml up -d --build app
```

The overlay applies a 180-second stop grace period. Do not use the overlay for an unrelated running deployment. To disable, set profiles to {"enabled":false} and recreate the app, or recreate without the overlay.

## Helm

Create a dedicated existing Kubernetes Secret from private environment values (one key per variable; JSON values without shell quotes). Set app.collection.enabled=true, app.collection.existingSecret to that secret name, app.replicaCount=1, app.terminationGracePeriodSeconds=180 app.security.apiAuthEnabled=true and app.security.networkPolicyEnabled=true with explicit allowedNetworks. Use a verified image built from this code; the chart's historical default image is not updated here. Review network egress controls and rendered manifests. Do not put secret values in Helm values. Restart the pod after secret changes. The chart does not provision egress policy or certificates.

## Observability

GET /api/collection/status uses existing API key policy. The status includes local-process state, not cluster-wide state. Prometheus metrics use only collector and outcome labels; Grafana provisions Collection Overview. Last observed leadership can be stale during an in-flight call. History of successful samples remains in PostgreSQL; scheduler status and counters reset on process restart.

## Limits

One active scheduler instance is recommended. Session advisory locks reduce duplicate dispatch but do not fence in-flight network I/O on database connection loss. Manual collectors in another process are not coordinated by this lock. The 180-second grace period is a deployment allowance, not a guaranteed shutdown deadline: DB operations or existing monitoring can delay shutdown. No automatic port alerts or retention. SNMP scheduled collection currently polls interfaces and counters, not the separate LLDP collector. Live hardware validation is outstanding.
