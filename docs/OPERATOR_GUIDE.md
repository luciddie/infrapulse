# InfraPulse — Руководство оператора (v2.2.0)

## 1. Вход и навигация
- Откройте Web UI и авторизуйтесь учётной записью `operator` или `admin`.
- Боковое меню сгруппировано по разделам (`Core`, `Discovery & Agents`, `Monitoring & Health`, `Network & Config`, `Fleet & Site`), поддерживает поиск и компактный режим.

## 2. Основные рабочие сценарии
- **Overview & Advanced Dashboard**: ключевые KPI, сетевая карта `Network Canvas`, блок `Recently seen`, `Monitoring freshness` и настраиваемые виджеты.
- **Devices**: поиск по IP/hostname/вендору, фильтрация по статусу/вендору/категории/сайту, переключение `Cards`/`Table`, экспорт CSV/JSON и импорт метаданных CSV. Клик по карточке/строке открывает `Device Inspector` (`Overview`, `Network`, `History`, `Incidents`).
- **Topology & Connection Map**: выбор режима `Auto` / `Confirmed L2` / `Logical`, группировка по подсетям `/24` (`Group subnets`, `Expand groups`), кнопка `Focus` и переходы по цепочкам связей.
- **Monitoring & SLA**: управление политиками `ping_batch`, проверка актуальности (`online`, `offline`, `stale`, `unknown`, `agent_unavailable`, `monitoring_paused`), аналитика SLA (`24h`, `7d`, `30d`, `90d`, `custom`) и графики latency/packet loss.
- **Incidents & Maintenance**: подтверждение/закрытие инцидентов (`acknowledge`/`resolve`) с комментарием оператора; создание окон обслуживания (`Maintenance Windows`) для подавления ложных алертов и исключения из SLA.
- **Reports Center**: предпросмотр и экспорт CSV/PDF отчётов (`inventory`, `availability`, `incidents`, `sla`, `changes`) за `24h`, `7d`, `30d`, `90d`, настройка периодических расписаний и скачивание архивов.
- **Integrations & Network Agents**: настройка коллекторов (MikroTik, ORIGO, Cudy, SNMP/LLDP/FDB) с поддержкой `Mock mode`, просмотр статусов агентов и очереди заданий.
