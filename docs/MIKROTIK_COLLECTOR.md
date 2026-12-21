# InfraPulse MikroTik Collector (v2.0.0-dev)

## Overview

`MikroTikConnector` (`app/integrations/mikrotik.py`) provides strictly **read-only** collection for MikroTik RouterOS v7 via **SSH** or **RouterOS REST API**, executed either directly from the backend or delegated to an authorized Windows Network Agent via typed `collector_collect` jobs.

## Security Model

1. **Strict Read-Only Command Allowlist**: Only fixed commands in `ROUTEROS_READONLY_SECTIONS` are permitted. User-supplied input is never interpolated into SSH commands or REST URLs.
2. **SSH Host Key Verification**: SSH connections require a pinned `ssh_host_key_sha256` fingerprint (`_PinnedHostKeyPolicy`) and fail closed on mismatch.
3. **TLS Verification**: REST API defaults to `https://` with TLS certificate verification enabled (`tls_verify=True` or custom `tls_ca_file`).
4. **Local Agent Credential References**: When delegated to Windows Network Agent, job payloads carry only `credential_ref` (never plaintext passwords or tokens). The agent resolves secrets locally from `INFRAPULSE_CRED_<REF>` or `%LOCALAPPDATA%\InfraPulse\agent_credentials.json`.
5. **Network Allowlist & Secret Redaction**: Targets are validated against `ALLOWED_NETWORKS` and `agent.allowed_cidrs`, and secrets are scrubbed from errors and logs.

## Collected Sections

- **System**: `/system/identity/print`, `/system/resource/print`, `/system/routerboard/print`
- **Network Inventory**: `/interface/print`, `/ip/address/print`, `/ip/arp/print`, `/ip/dhcp-server/lease/print`, `/ip/dhcp-server/print`, `/ip/pool/print`
- **Layer 2**: `/interface/bridge/print`, `/interface/bridge/port/print`, `/interface/bridge/host/print`, `/interface/vlan/print`, `/interface/list/member/print`, `/ip/neighbor/print`
- **HotSpot**: `/ip/hotspot/print`, `/ip/hotspot/profile/print`, `/ip/hotspot/active/print`, `/ip/hotspot/host/print`
- **Routing**: `/ip/route/print`, `/routing/table/print`

## Device Correlation & Segmentation Audit

`correlate_mikrotik_observations` (`app/services/mikrotik_correlation.py`) matches devices by MAC first (recording `DeviceIpHistory` on IP changes without creating duplicates or overwriting manual metadata), separates configured vs. observed VLANs, and generates evidence-backed findings (`conflicting_mac_ip_evidence`, `vlan_configuration_mismatch`, `unexpected_management_network_client`, `missing_observations`).

## Verification Scope

- Verified with synthetic RouterOS v7 fixtures and isolated mock SSH/REST servers (`tests/test_mikrotik_collector.py`).
- Live hotel RouterOS hardware collection requires explicit operator credentials and approval and is not claimed without live execution.
