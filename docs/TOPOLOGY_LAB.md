# InfraPulse Topology Lab (Isolated Synthetic Environment)

`app/services/topology_lab.py` provides a reproducible, fully isolated synthetic lab using RFC 5737 (`192.0.2.0/24`) addresses so developers and CI can verify the full L2/L3 correlation and incident pipeline without touching live hotel/production equipment.

## Covered Scenarios

1. **MikroTik RouterOS v7**: `system_identity`, `vlan_config`, `arp_entry`, `dhcp_lease`.
2. **ORIGO Managed Switches**: `lldp_neighbor` uplinks and `fdb_entry` trunk vs single-MAC access ports.
3. **Device Fleet**: Router, Managed Switches, Access Point (Cudy), IP Phone (Fanvil), Server, and Smart TV.
4. **Switch Outage & Correlation**: consecutive ICMP failures on a switch + downstream device.
5. **Port Movement & IP Change**: moving an endpoint from `Gi1/0/3` to `Gi1/0/8` while preserving manual metadata.
6. **Agent Unavailable**: offline agent reports `agent_unavailable` freshness without marking devices offline.
7. **Stale & Conflicting Data**: expired `NeighborObservation` and MAC conflicts tracked safely.

## Running Verification

```bash
DB_NAME=infrapulse_test pytest tests/test_topology_lab_v210.py
```
