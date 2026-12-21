# InfraPulse v2.0.0 — Switch & L2 Collectors (ORIGO, SNMP, LLDP, FDB)

## Overview

Phase 3 implements read-only Layer-2 switch and standard network telemetry collectors on top of the Universal Integration SDK (`app/integrations/network_collectors.py`):

- **`OrigoConnector` (`vendor="origo"`)**: Read-only collection for ORIGO OS3152 managed switches via SNMP (v2c/v3) or pinned SSH (`ORIGO_READONLY_COMMANDS`), covering system info, interfaces, FDB MAC tables, LLDP neighbors, VLANs, and PoE port status.
- **`SnmpSdkConnector` (`vendor="snmp"`)**: Bounded SNMPv2c / SNMPv3 collector for `SYSTEM_OIDS`, `INTERFACE_OIDS`, `BRIDGE_FDB_OIDS`, `LLDP-MIB`, and `dot1qVlanStaticName`.
- **`LldpSdkConnector` (`vendor="lldp"`)**: Focused read-only `LLDP-MIB` neighbor discovery.
- **`FdbSdkConnector` (`vendor="fdb"`)**: Focused read-only `BRIDGE-MIB` / `Q-BRIDGE-MIB` MAC forwarding table collector.

## Security & Safety Guarantees

1. **Strict Read-Only Operation**: No configuration writes, no `SET` SNMP PDUs, and fixed SSH command allowlist (`is_safe_origo_readonly_command`).
2. **Host-Key & Secret Protection**: SSH requires `ssh_host_key_sha256` pinning (`_PinnedHostKeyPolicy`); credentials remain encrypted at rest or resolved locally on `WindowsAgent` via `credential_ref`.
3. **Bounded Collection**: SNMP walks are capped at `_MAX_SNMP_ROWS = 2000` with explicit socket timeouts.
4. **Uplink vs Access Port Separation**: `correlate_switch_observations` (`app/services/switch_correlation.py`) separates multi-MAC uplink/trunk ports from single-MAC edge access ports before reporting `access_port_bindings` in `GET /api/integration-sdk/l2/latest`.
