from ipaddress import IPv4Network, ip_address, ip_network
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr, Field, model_validator
from sqlalchemy.engine import URL
from app.services.retention_policy import load_retention_policy


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True
    )

    environment: Literal["development", "staging", "production"] = "development"
    deployment_profile: Literal["generic", "office", "hotel", "datacenter", "custom"] = "generic"
    site_name: str = "Local Infrastructure"
    build_sha: str = "dev"
    postgres_password: SecretStr

    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "infrapulse"
    db_user: str = "infrapulse"
    db_pool_size: int = Field(default=15, ge=1, le=100)
    db_max_overflow: int = Field(default=25, ge=0, le=200)
    db_pool_timeout: int = Field(default=10, ge=1, le=60)

    api_auth_enabled: bool = False
    api_key: SecretStr | None = None
    active_diagnostics_enabled: bool = False
    network_policy_enabled: bool = False
    allowed_networks: str = ""
    rate_limit_enabled: bool = False
    rate_limit_requests: int = Field(default=120, ge=1, le=10000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)

    session_cookie_name: str = "infrapulse_session"
    csrf_cookie_name: str = "infrapulse_csrf"
    session_ttl_hours: int = Field(default=24, ge=1, le=168)
    session_remember_days: int = Field(default=30, ge=1, le=90)
    session_cookie_secure: bool | None = None
    auth_bootstrap_token: SecretStr | None = None
    trusted_proxies: str = ""
    auth_login_rate_limit_requests: int = Field(default=10, ge=1, le=200)
    auth_login_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    auth_lockout_threshold: int = Field(default=5, ge=3, le=50)
    auth_lockout_minutes: int = Field(default=15, ge=1, le=1440)

    @model_validator(mode="after")
    def validate_security(self):
        load_retention_policy(self.retention_policy_json.get_secret_value(),
                              api_auth_enabled=self.api_auth_enabled)
        if self.active_diagnostics_enabled and not (self.api_auth_enabled and self.network_policy_enabled):
            raise ValueError("Active diagnostics requires API authentication and network policy")
        if self.maintenance_enabled and not self.api_auth_enabled:
            raise ValueError("Maintenance requires API authentication")
        if self.environment == "production" and not self.api_auth_enabled:
            raise ValueError("Production environment requires API_AUTH_ENABLED=true")
        if self.api_auth_enabled:
            key = self.api_key.get_secret_value() if self.api_key else ""
            if len(key) < 32 or not key.isascii() or any(c.isspace() for c in key):
                raise ValueError("API authentication requires a valid key of at least 32 characters")
        try:
            networks = [IPv4Network(item.strip(), strict=True) for item in self.allowed_networks.split(",") if item.strip()]
        except ValueError:
            raise ValueError("ALLOWED_NETWORKS must contain valid IPv4 CIDRs") from None
        if self.network_policy_enabled and not networks:
            raise ValueError("Network policy requires at least one allowed CIDR")
        for item in self.trusted_proxies.split(","):
            raw = item.strip()
            if raw:
                try:
                    ip_network(raw, strict=False)
                except ValueError:
                    raise ValueError("TRUSTED_PROXIES must contain valid IP addresses or CIDRs") from None
        return self

    retention_policy_json: SecretStr = SecretStr('{"enabled":false}')
    maintenance_enabled: bool = False

    collection_profiles_json: SecretStr = SecretStr('{"enabled":false}')

    vlan_profiles_json: SecretStr = SecretStr('{"enabled":false}')

    backup_profiles_json: SecretStr = SecretStr('{"enabled":false}')
    backup_keyring_json: SecretStr | None = None
    configuration_drift_enabled: bool = False
    configuration_drift_notifications_enabled: bool = False

    port_alerts_enabled: bool = False
    port_alert_notifications_enabled: bool = False

    monitoring_enabled: bool = False
    monitoring_interval: int = Field(default=60, ge=1)
    monitoring_workers: int = Field(default=4, ge=1, le=16)
    agent_monitoring_scheduler_enabled: bool = True
    agent_monitoring_tick_seconds: int = Field(default=5, ge=1, le=60)
    integration_encryption_key: SecretStr | None = None
    integration_encryption_previous_keys: SecretStr | None = None
    incident_failure_threshold: int = Field(default=3, ge=1)
    service_incident_failure_threshold: int = Field(default=3, ge=1)
    telegram_enabled: bool = False
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    notifications_allow_private_targets: bool = False

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.db_user,
            password=self.postgres_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name
        )


settings = Settings()
