import os
import pytest

if os.environ.get("DB_NAME") != "infrapulse_test":
    raise RuntimeError(
        "Tests must run against infrapulse_test database"
    )

from app.config import settings
from app.database import engine
from sqlalchemy import text


if settings.db_name != "infrapulse_test":
    raise RuntimeError(
        "Unsafe database configuration"
    )


@pytest.fixture(autouse=True)
def clean_database():
    with engine.begin() as connection:
        database_name = connection.execute(
            text("SELECT current_database()")
        ).scalar_one()

        if database_name != "infrapulse_test":
            raise RuntimeError("Unsafe database connection")

        connection.execute(text(
            "TRUNCATE TABLE report_runs, report_schedules, dashboard_layouts, integration_collection_runs, integration_connections, monitoring_policies, auth_audit_logs, user_sessions, users, integration_snapshots, hotel_room_assignments, hotel_rooms, agent_jobs, network_agents, diagnostic_runs, retention_runs, maintenance_suppressions, maintenance_targets, maintenance_windows, vlan_inventory, configuration_drift_notifications, configuration_diffs, configuration_archives, configuration_backup_attempts, port_notifications, port_incidents, port_alert_rules, interface_samples, collection_runs, neighbor_observations, network_interfaces, device_events, device_tags, device_group_members, device_groups, "
            "ip_conflicts, device_ip_history, "
            "network_profiles, device_audit, service_incidents, "
            "service_checks, services, incident_history, incidents, "
            "scan_results, health_checks, scans, "
            "notification_delivery_history, notification_outbox, notification_rules, notification_channels, "
            "infrastructure_changes, config_snapshots_v2, devices, user_site_scopes, sites RESTART IDENTITY"
        ))

    yield