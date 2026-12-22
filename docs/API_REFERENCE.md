# InfraPulse — Документация API (v2.2.0)

## Аутентификация и защита
- **Web-сессии**: `POST /api/auth/setup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/status`. Для изменяющих запросов требуется cookie-сессия + заголовок `X-CSRF-Token`.
- **Серверный/CLI доступ**: заголовок `X-API-Key`.
- **Агентский runtime**: заголовок `X-Agent-Token`.
- **RBAC**: `viewer` (`GET`), `operator` (операционные изменения), `admin` (`/api/users`, системные настройки).

## Основные группы эндпоинтов
- **Health & Metrics**:
  - `GET /health` (liveness), `GET /ready` (readiness + БД), `GET /metrics` (Prometheus).
  - `GET /api/system/info` (версия, `build_sha`, `deployment_profile`, статус IEEE OUI).
- **Devices & Inventory**:
  - `GET /api/devices` (`q`, `status`, `vendor`, `category`, `site`, `sort`, `direction`, `limit`, `offset`), `GET /api/devices/summary`, `GET /api/devices/facets`.
  - `GET /api/devices/{id}/details-bundle`, `PATCH /api/devices/{id}`, `GET /api/devices/export`, `POST /api/devices/import-csv`.
- **Monitoring, SLA & Analytics**:
  - `GET/POST/PATCH /api/monitoring-policies`, `GET /api/monitoring-policies/freshness`.
  - `GET /api/analytics/sla` (`window=24h|7d|30d|90d|custom`, `sla_target`, `group_id`).
  - `GET /api/analytics/sla/devices/{device_id}/timeseries` (`window=24h|7d|30d|90d|custom`, `bucket_minutes`).
- **Reports Center**:
  - `GET /api/reports/preview`, `GET /api/reports/export` (`format=csv|pdf`, `window=24h|7d|30d|90d|custom`).
  - `GET/POST/PATCH/DELETE /api/reports/schedules`, `GET /api/reports/runs`, `GET /api/reports/runs/{id}/download`.
- **Incidents, Maintenance & Diagnostics**:
  - `GET /api/incidents`, `POST /api/incidents/{id}/acknowledge`, `POST /api/incidents/{id}/resolve`.
  - `GET/POST/DELETE /api/maintenance`, `GET /api/diagnostics/topology-analysis`.
- **Integrations & Agent Runtime**:
  - `GET/POST /api/integration-sdk/connections`, `POST /api/integration-sdk/connections/{id}/test`, `POST /api/integration-sdk/connections/{id}/collect`.
  - `POST /api/agent-runtime/heartbeat`, `POST /api/agent-runtime/jobs/claim`, `POST /api/agent-runtime/jobs/{job_uid}/lease-heartbeat`, `POST /api/agent-runtime/jobs/{job_uid}/collector-results`.
