from app import __version__
import logging
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from app.api.network import router as network_router
from app.api.network_profiles import router as network_profiles_router
from app.api.devices import router as devices_router
from app.api.events import router as events_router
from app.api.topology import router as topology_router
from app.api.assets import router as assets_router
from app.api.history import router as history_router
from app.api.health import router as health_router
from app.api.incidents import router as incidents_router
from app.api.port_incidents import router as port_incidents_router
from app.api.configuration_backups import router as configuration_backups_router
from app.api.configuration_diffs import router as configuration_diffs_router
from app.api.vlan_inventory import router as vlan_inventory_router
from app.api.maintenance import router as maintenance_router
from app.api.storage import router as storage_router
from app.api.diagnostics import router as diagnostics_router
from app.api.operations import router as operations_router
from app.api.services import router as services_router
from app.api.agents import router as agents_router, runtime_router as agent_runtime_router
from app.api.hotel import router as hotel_router, classify_router as device_classify_router
from app.api.integrations import router as integrations_router
from app.api.auth import router as auth_router
from app.api.monitoring_policies import router as monitoring_policies_router
from app.api.analytics import router as analytics_router
from app.api.dashboard import router as dashboard_router
from app.api.reports import router as reports_router
from app.api.users import router as users_router
from app.api.sites import router as sites_router
from app.api.changes import router as changes_router
from app.api.notifications import router as notifications_router
from app.api.integrations_sdk import router as integrations_sdk_router
from app.api.rca import router as rca_router
from app.api.config_v2 import router as config_v2_router
from contextlib import asynccontextmanager
from app.api.service_incidents import router as service_incidents_router
from app.api.metrics import router as metrics_router

from app.config import settings
from app.security import rate_limiter, require_admin, require_api_key
from app.database import check_database
from app.metrics import MONITORING_ENABLED, MONITORING_INTERVAL_SECONDS
from app.services.scheduler import scheduler
from app.services.collection_lifecycle import collection_scheduler
from app.services.retention_scheduler import retention_scheduler
from app.services.monitoring_scheduler import agent_monitoring_scheduler
from app.services.operations_scheduler import operations_scheduler

@asynccontextmanager
async def lifespan(app: FastAPI):
    MONITORING_ENABLED.set(1 if settings.monitoring_enabled else 0)
    MONITORING_INTERVAL_SECONDS.set(settings.monitoring_interval)
    try:
        collection_scheduler.start(settings.collection_profiles_json.get_secret_value())
        retention_scheduler.start()
        if settings.agent_monitoring_scheduler_enabled:
            agent_monitoring_scheduler.start()
        if settings.monitoring_enabled:
            scheduler.start()
        operations_scheduler.start()
        yield
    finally:
        for stop_fn in (
            operations_scheduler.stop,
            agent_monitoring_scheduler.stop,
            retention_scheduler.stop,
            collection_scheduler.stop,
            scheduler.stop,
        ):
            try:
                stop_fn()
            except Exception:
                pass
        MONITORING_ENABLED.set(0)

app = FastAPI(
    title="InfraPulse",
    version=__version__,
    lifespan=lifespan
)

_security_logger = logging.getLogger("infrapulse.security")


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if settings.rate_limit_enabled and request.url.path.startswith("/api/"):
        client_host = request.client.host if request.client else "unknown"
        allowed, retry_after = rate_limiter.check(
            client_host,
            settings.rate_limit_requests,
            settings.rate_limit_window_seconds,
        )
        if not allowed:
            _security_logger.warning("event=rate_limit_exceeded path=%s", request.url.path)
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded"},
                headers={"Retry-After": str(retry_after)},
            )
    return await call_next(request)

app.include_router(network_router, dependencies=[Depends(require_api_key)])
app.include_router(network_profiles_router, dependencies=[Depends(require_api_key)])
app.include_router(devices_router, dependencies=[Depends(require_api_key)])
app.include_router(events_router, dependencies=[Depends(require_api_key)])
app.include_router(topology_router, dependencies=[Depends(require_api_key)])
app.include_router(assets_router, dependencies=[Depends(require_api_key)])
app.include_router(history_router, dependencies=[Depends(require_api_key)])
app.include_router(health_router, dependencies=[Depends(require_api_key)])
app.include_router(incidents_router, dependencies=[Depends(require_api_key)])
app.include_router(port_incidents_router, dependencies=[Depends(require_api_key)])
app.include_router(configuration_backups_router, dependencies=[Depends(require_api_key)])
app.include_router(configuration_diffs_router, dependencies=[Depends(require_api_key)])
app.include_router(vlan_inventory_router, dependencies=[Depends(require_api_key)])
app.include_router(maintenance_router, dependencies=[Depends(require_api_key)])
app.include_router(storage_router, dependencies=[Depends(require_api_key)])
app.include_router(diagnostics_router, dependencies=[Depends(require_api_key)])
app.include_router(operations_router, dependencies=[Depends(require_api_key)])
app.include_router(services_router, dependencies=[Depends(require_api_key)])
app.include_router(agents_router, dependencies=[Depends(require_api_key)])
app.include_router(hotel_router, dependencies=[Depends(require_api_key)])
app.include_router(device_classify_router, dependencies=[Depends(require_api_key)])
app.include_router(integrations_router, dependencies=[Depends(require_api_key)])
app.include_router(auth_router)
app.include_router(monitoring_policies_router, dependencies=[Depends(require_api_key)])
app.include_router(analytics_router, dependencies=[Depends(require_api_key)])
app.include_router(dashboard_router, dependencies=[Depends(require_api_key)])
app.include_router(reports_router, dependencies=[Depends(require_api_key)])
app.include_router(users_router, dependencies=[Depends(require_api_key), Depends(require_admin)])
app.include_router(sites_router, dependencies=[Depends(require_api_key)])
app.include_router(changes_router, dependencies=[Depends(require_api_key)])
app.include_router(notifications_router, dependencies=[Depends(require_api_key)])
app.include_router(integrations_sdk_router, dependencies=[Depends(require_api_key)])
app.include_router(rca_router, dependencies=[Depends(require_api_key)])
app.include_router(config_v2_router, dependencies=[Depends(require_api_key)])
app.include_router(agent_runtime_router)
app.include_router(service_incidents_router, dependencies=[Depends(require_api_key)])
app.include_router(metrics_router)

@app.get("/")
def root():
    return {
        "name": "InfraPulse",
        "version": __version__,
        "status": "running"
    }


@app.get("/health")
def health():
    return {
        "status": "healthy"
    }


@app.get("/ready")
def ready():
    try:
        is_ready = check_database()
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Database is not ready"
        )

    if not is_ready:
        raise HTTPException(
            status_code=503,
            detail="Database is not ready"
        )

    return {
        "status": "ready",
        "database": "connected"
    }


@app.get("/api/monitoring/config", dependencies=[Depends(require_api_key)])
def monitoring_config():
    return {
        "enabled": settings.monitoring_enabled,
        "interval_seconds": settings.monitoring_interval,
        "workers": settings.monitoring_workers,
        "device_failure_threshold": settings.incident_failure_threshold,
        "service_failure_threshold": settings.service_incident_failure_threshold,
        "scheduler_running": bool(scheduler.thread and scheduler.thread.is_alive()),
        "configuration_source": "environment",
        "network_policy_enabled": settings.network_policy_enabled,
        "telegram_enabled": settings.telegram_enabled,
    }


@app.get("/api/collection/status", dependencies=[Depends(require_api_key)])
def collection_status():
    """Local scheduler state; no network I/O or credential disclosure."""
    return collection_scheduler.status()
