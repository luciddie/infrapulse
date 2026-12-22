# InfraPulse — Инструкция аварийного восстановления (Disaster Recovery)

## 1. Целевые и измеренные показатели (DR-стенд `v2.2.0-rc.6`)
- **Целевой RTO**: <= 5 минут (при наличии готовых образов и дампа PostgreSQL).
- **Целевой RPO**: <= 24 часа (ежедневный дамп `\InfraPulse-Daily-Backup`; уменьшается до минут при более частом `pg_dump`).
- **Подтверждённые замеры на изолированном DR-стенде**: фиксируются при каждом прогоне `pg_dump` -> чистый `docker compose` -> `pg_restore` -> `alembic upgrade head` -> `/ready`.

## 2. Пошаговое восстановление на чистый стенд
1. Подготовьте новый каталог развёртывания с `compose.yml` (зафиксированные SHA256-дайджесты образов) и `.env` (секреты `POSTGRES_PASSWORD`, `API_KEY`, `INTEGRATION_ENCRYPTION_KEY`, `AUTH_BOOTSTRAP_TOKEN`).
2. Проверьте целостность резервной копии (`Get-FileHash <backup.dump> -Algorithm SHA256`).
3. Запустите только PostgreSQL:
   ```powershell
   docker compose up -d postgres
   ```
4. Создайте целевую БД и восстановите дамп:
   ```powershell
   docker compose exec -T postgres pg_restore -U infrapulse -d <db_name> --clean --if-exists /backups/<backup.dump>
   ```
5. Запустите миграции, backend и frontend:
   ```powershell
   docker compose up -d --wait
   ```
6. Проверьте целостность:
   - `GET /ready` -> `{"status":"ready","database":"connected"}`
   - `docker compose exec -T app alembic current` -> `n1c2d3e4f5a6 (head)`
   - Вход в Web UI под существующей учётной записью администратора, сохранность `devices`, `users`, `integration_connections`, `neighbor_observations`, `health_checks`, `report_schedules` и `report_runs`.
7. Переподключите `Windows Network Agent` с сохранённым `INFRAPULSE_AGENT_TOKEN`.
