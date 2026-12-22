# InfraPulse — Руководство системного администратора (v2.2.0)

## 1. Назначение и архитектура
InfraPulse — платформа мониторинга и инвентаризации сетевой инфраструктуры (FastAPI + PostgreSQL 17 + React/Obsidian UI + Windows Network Agent).

## 2. Требования к ресурсам и PostgreSQL
- **Минимальные ресурсы**: 2 vCPU, 2 GiB RAM, 10 GiB SSD (до 1 000 устройств).
- **Рекомендуемые для масштаба 10 000 устройств / 10M+ `health_checks`**: 4 vCPU, 4–8 GiB RAM, NVMe SSD (около 1.8 GiB на 10M записей `health_checks`).
- **Настройки PostgreSQL 17**: `max_connections >= 120`, `shared_buffers >= 512MB`, `effective_cache_size >= 1536MB`, регулярный `autovacuum`.
- **Пул соединений и воркеры Backend**:
  - `DB_POOL_SIZE=15` (по умолчанию), `DB_MAX_OVERFLOW=25`, `DB_POOL_TIMEOUT=10`.
  - `UVICORN_WORKERS=1` (по умолчанию; допускается `2` при отключённых или leader-locked планировщиках — все планировщики защищены `pg_try_advisory_lock`).

## 3. Обязательные переменные безопасности
- `ENVIRONMENT=production`, `API_AUTH_ENABLED=true`
- `POSTGRES_PASSWORD`, `API_KEY`, `AUTH_BOOTSTRAP_TOKEN`
- `INTEGRATION_ENCRYPTION_KEY` (Fernet key для шифрования учётных данных интеграций)
- `NETWORK_POLICY_ENABLED=true`, `ALLOWED_NETWORKS=<CIDR>`
- `TRUSTED_PROXIES=<proxy_ip>` (при терминации TLS на reverse proxy)

## 4. Управление пользователями и RBAC
- Роли: `admin` (полный доступ), `operator` (управление устройствами, политиками, инцидентами, отчётами), `viewer` (только чтение).
- Восстановление администратора из CLI: `python -m app.cli.recover_admin`.

## 5. Резервное копирование, Retention и Observability
- Ежедневный дамп: `pg_dump -Fc` + проверка SHA-256 и тестовый `pg_restore` на изолированной БД.
- Очистка истории: настраивается через `RETENTION_POLICY_JSON` (минимум 30 дней / `keep_latest=100` для `health_checks`).
- Метрики Prometheus: `http://app:8000/metrics`; дашборды Grafana и правила Alertmanager находятся в `monitoring/`.
