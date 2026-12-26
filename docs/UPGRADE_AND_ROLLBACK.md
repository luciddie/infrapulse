# Upgrade & Rollback Guide

## Cosmos Stay: v2.0.2 (`1d8df13`) -> v2.3.0-rc.10

> **Фактическая базовая версия рабочего стенда** (`C:\AI\InfraPulse-v180-demo`): `v2.0.2` (`BUILD_SHA=1d8df13`, схема Alembic `f3a4b5c6d7e8`, БД `infrapulse_demo`, порт `127.0.0.1:8088`).
> **Целевой релиз-кандидат**: `v2.3.0-rc.10` (схема Alembic `t7c8d9e0f1a2`).

### 1. Подготовка, предварительная сверка прав и резервное копирование

1. Зафиксировать текущее состояние до обновления (устройства, пользователи по ролям, история `health_checks`):
   ```powershell
   docker compose exec -T postgres psql -U infrapulse -d infrapulse_demo -c "SELECT (SELECT count(*) FROM devices) AS devices, (SELECT count(*) FROM users) AS users, (SELECT count(*) FROM health_checks) AS health_checks;"
   docker compose exec -T postgres psql -U infrapulse -d infrapulse_demo -c "SELECT id, username, role, is_active FROM users ORDER BY id;"
   ```
   **Предварительная сверка прав**: при миграции до `v2.3.0-rc.10` (`t7c8d9e0f1a2`) все существующие учётные записи получают `site_scoped = true`.
   - Пользователи с ролью `admin` сохраняют глобальный доступ без ограничений.
   - Все активные `operator` и `viewer` без назначенных `user_site_scopes` **автоматически глобальные права НЕ получают** (видят `0` устройств и `0` отчётов до явного назначения `Sites` администратором).
   - Проверить список пользователей, которым потребуется назначить `Sites` перед допуском к работе:
     ```powershell
     docker compose exec -T app python scripts/audit_user_site_scopes.py
     ```
2. Снять сжатую резервную копию БД (`pg_dump -Fc`) и рассчитать SHA-256:
   ```powershell
   docker compose exec -T postgres pg_dump -U infrapulse -d infrapulse_demo -Fc -f /tmp/pre_v230_rc9.dump
   docker compose cp postgres:/tmp/pre_v230_rc9.dump .\backups\pre_v230_rc9.dump
   Get-FileHash .\backups\pre_v230_rc9.dump -Algorithm SHA256
   ```
3. **Проверка резервной копии на изолированной БД** (до обновления основного стека):
   - Восстановить `pre_v230_rc9.dump` во временный контейнер PostgreSQL 17 (`pg_restore -U infrapulse -d infrapulse_verify`).
   - Сверить количество строк в `devices`, `users`, `health_checks`, `agent_jobs`, `integration_connections` и убедиться в отсутствии ошибок `pg_restore`.
4. Сохранить резервную копию текущего `compose.yml` (`copy compose.yml compose.v202.bak.yml`) и текущего `agent/windows_agent.py`.

### 2. Обновление стека

1. В `compose.yml` (в обоих сервисах `migrate` и `app`, а также `frontend`) заменить digest образов на аттестованные образы `v2.3.0-rc.9`:
   - Backend (`migrate`, `app`): `ghcr.io/luciddie/infrapulse@sha256:fa4b25a1849bbadfea2ebf340076a0d5e84daeb96ee6c18ed1344b9bd12c8c9a`
   - Frontend (`frontend`): `ghcr.io/luciddie/infrapulse-frontend@sha256:3989cee0925af4f80d9369985c3e2bb27d053204e641048a7cb15b23081bb7ad`
   - В `environment` для production оставить `NOTIFICATIONS_ALLOW_PRIVATE_TARGETS: "false"` (значение по умолчанию) и обновить `BUILD_SHA: "7153ede"`.
2. Загрузить образы и выполнить обновление:
   ```powershell
   docker compose pull
   docker compose up -d --wait
   ```
   Сервис `migrate` последовательно выполнит 13 миграций от `f3a4b5c6d7e8` (`v2.0.2`) до `s6b7c8d9e0f1` (`v2.3.0-rc.9` `head`), включая создание `sites`, `user_site_scopes`, `infrastructure_changes`, `notification_*`, `config_snapshots_v2` и привязку существующих данных к базовому `Site`.

### 3. Проверка целостности и готовности после обновления

1. Проверить готовность приложения и миграцию:
   ```powershell
   Invoke-RestMethod http://127.0.0.1:8088/ready
   docker compose exec -T app alembic current
   ```
   Ожидается `status: ok` / `database: connected` и `t7c8d9e0f1a2 (head)`.
2. Сверить целостность данных и назначить доступ `operator`/`viewer` после миграции:
   - Количество `devices`, `users`, `health_checks`, `neighbor_observations`, `agent_jobs` совпадает с предмиграционными значениями; `id` и `device_uid` сохраняются.
   - В таблице `sites` создаются записи для каждого уникального непустого значения `devices.site`, а соответствующие устройства получают `site_id`. Устройства с `site IS NULL` или `site = ''` сохраняют `site_id IS NULL` и привязываются к нужному `Site` администратором после обновления (или через UI `Sites`).
   - **Назначение прав после миграции**: глобальные права `operator`/`viewer` автоматически **не выдаются** (`site_scoped = true`, пустой список `user_site_scopes` даёт `0` устройств). После миграции администратор запускает `scripts/audit_user_site_scopes.py`, затем для каждого `operator`/`viewer` явно назначает разрешённые `Sites` через UI `Sites / Users` или API `PUT /api/users/{user_id}/site-scopes` с `{"site_ids": [<site_id>, ...]}` (либо явный `{"global_access": true}`, если требуется глобальный оператор).
   - **Отзыв последнего `Site`**: при передаче `{"site_ids": []}` флаг `site_scoped` остаётся `true`, а пользователь немедленно теряет доступ ко всем объектам (`0` устройств, `0` снимков, `0` отчётов, открытый инспектор очищается при обновлении).
   - Таблица `notification_outbox` не накапливает просроченных `pending`-записей.
3. Обновить `agent/windows_agent.py` на рабочей станции NOC до `2.3.0-rc.9` с сохранением прежнего токена и параметров Task Scheduler (предварительно агент `2.0.2` сохраняет совместимость с API `v2.3.0-rc.9`).

### 4. План отката на `v2.0.2` (`1d8df13`)

> При необходимости отката с `v2.3.0-rc.9` на `v2.0.2` предпочтительно восстановление предмиграционного дампа в отдельную или пересозданную чистую БД, чтобы гарантировать 100% соответствие схемы и данных состоянию до обновления.
> **Порядок действий с записями, созданными после резервного копирования (RPO)**: любые записи (`devices`, `health_checks`, `agent_jobs`, `sites`, `notification_outbox`, `config_snapshots_v2`), созданные **после** снятия предмиграционного дампа, в восстановленную БД `v2.0.2` **не попадают**. Перед удалением или заменой БД периода работы на `RC9` снимите отдельный дамп/CSV-экспорт новых записей (или переключите `v2.0.2` на отдельную восстановленную БД `infrapulse_demo_rb`, сохранив исходную БД `RC9` для последующего разбора).

> **Контрольные замеры изолированной репетиции (`infrapulse-reh`)**: простой при обновлении `v2.0.2 -> v2.3.0-rc.9` составил `42.17 s` до `/ready` (`42.49 s` до входа оператора); простой при откате через `pg_restore` в отдельную БД и запуске `v2.0.2` — `46.22 s` до `/ready` (`46.56 s` до входа оператора).

1. Остановить `app`, `frontend` и Windows Agent:
   ```powershell
   docker compose stop app frontend
   ```
2. Пересоздать БД `infrapulse_demo` и восстановить проверенный дамп `pre_v230_rc9.dump`:
   ```powershell
   docker compose exec -T postgres psql -U infrapulse -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='infrapulse_demo' AND pid <> pg_backend_pid();"
   docker compose exec -T postgres psql -U infrapulse -d postgres -c "DROP DATABASE infrapulse_demo; CREATE DATABASE infrapulse_demo OWNER infrapulse;"
   docker compose cp .\backups\pre_v230_rc9.dump postgres:/tmp/pre_v230_rc9.dump
   docker compose exec -T postgres pg_restore -U infrapulse -d infrapulse_demo /tmp/pre_v230_rc9.dump
   ```
3. Восстановить `compose.yml` из `compose.v202.bak.yml` (образы `1d8df13`: `ghcr.io/luciddie/infrapulse@sha256:94a42622ddaf99208fc8fe0f54f087e06a0688414e558f4c1bc48edfc62524f4` и `ghcr.io/luciddie/infrapulse-frontend@sha256:da0b09c7a90fc15be9b010196376ca403298ed18e9511b675c3b335d4773105e`) и выполнить `docker compose up -d --wait`.
4. Вернуть резервную копию `agent/windows_agent.py` (`2.0.2`) и запустить задачу агента.
5. Проверить `http://127.0.0.1:8088/ready`, `alembic current` (`f3a4b5c6d7e8`), вход администратора и сохранность всех устройств и `health_checks`.

---

## v2.1.0 -> v2.2.0

### Upgrade

1. Back up the PostgreSQL database before upgrading and verify the backup checksum/restore on an isolated database:
   ```powershell
   docker compose exec -T postgres pg_dump -U infrapulse -d <db_name> -Fc -f /tmp/pre_v220.dump
   ```
2. Pin the verified `v2.2.0` immutable GHCR digests (`infrapulse` and `infrapulse-frontend`) in `compose.yml`.
3. Deploy the updated stack:
   ```powershell
   docker compose up -d --wait
   ```
   The `migrate` service runs `alembic upgrade head` (`g4b5c6d7e8f9` -> `m0b1c2d3e4f5`).
4. Verify `/ready` returns `connected` and `alembic current` reports `m0b1c2d3e4f5 (head)`.

### Rollback

1. Stop `app` and `frontend` (`docker compose stop app frontend`).
2. Either restore the pre-upgrade dump into a clean database, or downgrade the schema (`alembic downgrade g4b5c6d7e8f9`).
3. Revert `compose.yml` to the pinned `v2.1.0` image digests and run `docker compose up -d --wait`.
