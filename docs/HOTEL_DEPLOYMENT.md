# Cosmos Stay Hotel Deployment Guide (v1.9.0)

## Architecture

- **Frontend**: `127.0.0.1:8088` (Nginx unprivileged, read-only rootfs, `depends_on: app: condition: service_healthy`)
- **Backend & PostgreSQL**: isolated on internal Docker network (`internal: true`), never published externally.
- **Windows Network Agent**: native Python process on the Windows NOC workstation bridging `192.168.0.0/20` to `http://127.0.0.1:8088/api/agent-runtime/*`.

## Operations CLI (`scripts/hotel/infrapulse-ctl.ps1`)

- `Start`: starts containers and waits for `http://127.0.0.1:8088/ready`.
- `Stop` / `Restart` / `Status`: container lifecycle, RAM/disk/stats reporting.
- `Backup`: creates a compressed PostgreSQL dump (`pg_dump -Fc`) with SHA-256 verification.
- `Restore -BackupFile <path>`: restores a dump cleanly.
- `Install-StartupTask`: registers Windows startup task for automatic recovery after reboot.

## Known Limitations & Blockers

- **MikroTik RouterOS (`192.168.1.1`)**: read-only API integration requires operator-supplied RouterOS read-only credentials in deployment configuration.
- **ORIGO OS3152 Switches (`192.168.4.90–192.168.4.101`)**: SNMP/LLDP collection requires confirmed read-only SNMP/management credentials on the switches.
- **Sber TV Identification**: MAC OUI (`Guangzhou Shiyuan`) alone produces `Probable TV`; `Confirmed TV` requires corroborating DHCP/DNS hostname, LLDP, switch port, or imported hotel room CSV registry.
