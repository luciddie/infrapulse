# InfraPulse — Матрица поддерживаемого оборудования (v2.2.0)

| Производитель / Модель | Категория | Протокол / Интеграция | Режим | Собираемые данные | Ограничения |
|---|---|---|---|---|---|
| **MikroTik CCR2004 / RouterOS v7** | Router | REST API (HTTPS) / Read-only SSH (pinned host key) | Read-only | Identity, CPU/RAM/Uptime, Interfaces, IP, ARP, DHCP leases, Bridges/VLAN, LLDP/MNDP, HotSpot | Не требует записи в конфиг роутера |
| **ORIGO OS3152** | Managed Switch | SNMPv2c/v3, Read-only SSH, LLDP, FDB | Read-only | Интерфейсы, FDB MAC-таблица, LLDP-соседи, VLAN, uplink vs access порты | Для SSH требуется pinned host key |
| **Cudy AP1300 / Cudy C200P** | Access Point / Controller | Импорт JSON/CSV + ICMP/ARP/OUI классификация | Import-only + Discovery | Привязка к подсетям/VLAN, MAC/OUI, статус доступности | Прямой live API-коллектор не используется |
| **Fanvil (IP-телефоны)** | IP Phone | ICMP, ARP/DHCP/LLDP корреляция, OUI, Hotel Room Mapping | Read-only | MAC, IP, порт коммутатора, привязка к номеру/зоне | Классификация по OUI + DHCP/LLDP |
| **Sber Smart TV** | Smart TV | ICMP, OUI, multi-signal `sber-tv-candidates` | Read-only | `Confirmed TV` / `Probable TV` / `Unidentified` с доказательной базой | Требует OUI-базу или DHCP/ARP сигналы |
| **Windows Network Agent** | Agent Host | `X-Agent-Token` HTTP(S), ICMP, Windows ARP, bounded DNS | Active/Monitor | Сегментированный `/24` discovery, `ping_batch`, `collector_collect` | Требует разрешённый маршрут (allowlist VPN) |
