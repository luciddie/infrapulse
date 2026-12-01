# Security and deployment boundaries

InfraPulse is a trusted-operator lab, not a public multi-tenant service.
Keep the API on loopback or a restricted private network. Use TLS and
access controls at a trusted reverse proxy before any remote access.

## Optional application controls

For local Python or Docker Compose, set these in the private, ignored
.env file (never commit it):

```dotenv
API_AUTH_ENABLED=true
API_KEY=
NETWORK_POLICY_ENABLED=true
ALLOWED_NETWORKS=127.0.0.1/32,192.0.2.0/24
```

Generate your own random key using Python secrets.token_urlsafe(32)
and populate API_KEY privately. The example CIDRs are loopback and
documentation space; replace them only with networks you administer
or have explicit authorization to monitor. All /api routes require
X-API-Key when enabled. Root, health, readiness, metrics and API
documentation remain accessible; restrict these at the network layer.
Use the Swagger Authorize control to supply the key.

The application rejects missing or short keys and empty enabled
allowlists at startup. CIDRs are comma separated, canonical IPv4
networks. Each requested range must fit inside one allowed CIDR.
The policy covers discovery and device/service checks, including
scheduler execution and direct scanner CLI. It is not a host firewall
or Kubernetes egress policy. DNS, database and notification traffic
are not controlled by this application allowlist.

Both controls default to disabled for existing local lab integrations.
Ansible-managed lab validation deliberately retains disabled controls;
protected Ansible deployment is not supported by this workflow.
Registry Compose inherits the base Compose settings; its automated
deployment verification currently assumes the default lab mode.

## Helm

Set app.security.apiAuthEnabled and app.security.networkPolicyEnabled
to true, and app.security.allowedNetworks to your authorized CIDRs.
Create a separate Kubernetes Secret in the release namespace named
infrapulse-api-key (or set app.security.apiKeySecretName) with key
API_KEY. Do not put secret contents into values files or ConfigMaps.
The default chart digest now points to the attested 1.0.0 image.
Use only verified images containing the security implementation when
overriding this digest. Protected runtime was exercised in isolated
CI Kind using a CI-built image of the release source. Health probes and metrics remain
unauthenticated. Restart the application after rotating its Secret.

## Limitations

A shared API key is not per-user identity, RBAC or rate limiting.
Scan locking and scheduler coordination are process-local; run one
application replica for active monitoring. NetworkPolicy enforcement
requires a compatible CNI. No production SLA or HA database is claimed.
Container environment secrets are visible to privileged Docker/cluster
administrators. Security logging currently records denial events only.
Do not expose Grafana with default credentials or expose PostgreSQL.
