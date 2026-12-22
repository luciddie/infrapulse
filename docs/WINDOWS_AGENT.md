# InfraPulse Windows Network Agent

## Overview

The native Windows Network Agent (`agent/windows_agent.py`) runs directly on a Windows workstation connected to the physical hotel LAN (`192.168.0.0/20`) so InfraPulse can perform ICMP discovery, Windows ARP inspection, bounded DNS resolution, IEEE OUI vendor lookup, and limited `ping_batch` monitoring even when Backend and PostgreSQL run inside isolated Docker networks.

## Key Safety & Stability Features

- **Physical interface auto-selection & VPN/WSL/Docker exclusion**: automatically excludes `happ-default-tun`, `vEthernet (WSL)`, `vEthernet (Default Switch)`, `VirtualBox Host-Only`, and virtual/loopback adapters (`is_virtual_or_vpn_interface`).
- **Route verification**: validates the OS IPv4 route (`verify_route_for_cidr`) before scanning so traffic does not leak into a VPN tunnel.
- **Single-instance lock**: `acquire_single_instance_lock()` prevents duplicate background agent processes.
- **Authentication & scope**: authenticates with `X-Agent-Token` (stored as SHA-256 hash on Backend) and enforces `ALLOWED_NETWORKS` + per-agent `allowed_cidrs`.
- **Priority & idempotency**: `ping_batch` monitoring jobs take priority over discovery scans; completed/cancelled job results cannot be re-imported; stale running jobs (>600s lease) are reclaimed.

## Usage

```powershell
# Interactive run
.\scripts\hotel\start-agent.ps1 -ServerUrl http://127.0.0.1:8088 -Token "<agent-token>"

# Register Windows logon task
.\scripts\hotel\infrapulse-ctl.ps1 Install-Agent

# Remove Windows logon task
.\scripts\hotel\infrapulse-ctl.ps1 Uninstall-Agent
```

## Upgrade & Rollback

1. Keep the agent configuration (`INFRAPULSE_SERVER_URL`, `INFRAPULSE_AGENT_TOKEN`, `INFRAPULSE_ALLOWED_VPN_INTERFACES`, and Task Scheduler parameters) outside `agent/windows_agent.py`.
2. **Upgrade**: stop the running agent task/process, back up the current `agent/windows_agent.py`, deploy the updated release files, and start the agent again (`AGENT_VERSION` updates automatically on the next heartbeat without changing the token).
3. **Rollback**: stop the agent, restore the backed-up `agent/windows_agent.py`, and start the task/process with the preserved configuration.
