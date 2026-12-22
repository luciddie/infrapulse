# InfraPulse v2.2.0 — Приёмочные сценарии и чек-лист Cosmos Stay

> Все сценарии предварительно воспроизведены в изолированной лаборатории с синтетическими данными (RFC 5737) и mock-ответами коллекторов.

## 1. Набор воспроизводимых сценариев и mock-ответов
- **MikroTik (CCR2004, `192.0.2.1`)**:
  - Mock-источник: `app/services/integration_mock.py` + `build_synthetic_mikrotik_observations()` (`app/services/topology_lab.py`).
  - Проверяемые данные: `system_identity` (`Lab-CCR2004`, RouterOS `7.16`), `interface` (`sfp-sfpplus1`), `dhcp_lease` (`cudy-ap-lab-1`, `fanvil-lab-101`, `sber-tv-lab-1`).
  - Команда проверки без реальной сети: создать `IntegrationConnection(vendor="mikrotik", mock_mode=True)` -> `Test` -> `Collect`.
- **ORIGO (OS3152, `192.0.2.10` / `192.0.2.11`)**:
  - Mock-источник: `build_synthetic_origo_observations()` + L2 корреляция (`correlate_switch_observations`).
  - Проверяемые данные: LLDP-соседи (`Te1/0/2 -> Te1/0/1`), FDB access-port bindings (`Gi1/0/8`, VLAN 10), отображение в `Connection Map` с бейджем `Confirmed`.
- **Cudy (AP1300 / C200P)**:
  - Импорт JSON/CSV через `/api/integrations/cudy/import`, сверка числа точек доступа и привязки к VLAN в `Segmentation Audit`.
- **Fanvil (IP-телефоны) & Sber TV**:
  - Автоматическая классификация по OUI + DHCP hostname + `sber-tv-candidates` + привязка к `Hotel Rooms`.
- **Windows Network Agent**:
  - Heartbeat (`AGENT_VERSION = 2.2.0`), `ping_batch` приоритет, `lease_token` fencing (`409` на просроченный токен), single-instance lock, восстановление после `503`.

## 2. Чек-лист будущей приёмки на Cosmos Stay (физический стенд)
- [ ] Создать свежий `pg_dump` рабочей БД Cosmos Stay и проверить SHA-256.
- [ ] Обновить `compose.yml` на подписанные образы `v2.2.0`, выполнить `docker compose up -d --wait`.
- [ ] Проверить `/ready`, `alembic current`, сохранность 437+ устройств и истории `health_checks`.
- [ ] Проверить подключение `cosmos-windows-agent` (версия `2.2.0` в UI `Network Agents`).
- [ ] Выполнить read-only сбор **MikroTik CCR2004** (`192.168.1.1`) — проверить DHCP, ARP, Interfaces, Bridge Hosts.
- [ ] Выполнить read-only сбор **ORIGO OS3152** (`192.168.4.90–101`) — проверить LLDP/FDB и `Connection Map`.
- [ ] Импортировать актуальную выгрузку **Cudy C200P** и сверить количество AP.
- [ ] Проверить классификацию **Fanvil** и **Sber TV** и отображение в `Hotel Rooms`.
- [ ] Проверить 3 последовательных цикла `ping_batch`, SLA (`24h`/`7d`/`30d`/`90d`) и экспорт CSV/PDF отчётов.
