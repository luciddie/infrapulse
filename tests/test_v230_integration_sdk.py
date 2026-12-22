"""Backend tests for v2.3.0 Phase 2B — Integration SDK v2."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.integrations.registry import (
    ConnectorCircuitBreaker,
    ConnectorManifest,
    ConnectorRateLimiter,
    circuit_breaker,
    connector_rate_limiter,
    connector_registry,
    negotiate_agent_capabilities,
)
from app.integrations.sdk import GenericReadOnlyConnector, get_connector
from app.main import app

client = TestClient(app)


def test_builtin_connector_manifests_and_schemas():
    manifests = {m.vendor: m for m in connector_registry.list_manifests()}
    for vendor in ("mikrotik", "origo", "cudy", "snmp", "lldp", "fdb", "generic"):
        assert vendor in manifests
        m = manifests[vendor]
        assert m.contract_version.startswith("2.")
        assert isinstance(m.config_schema, dict)
        assert "properties" in m.config_schema
        assert isinstance(m.credential_schema, dict)
        assert "properties" in m.credential_schema
        conn = get_connector(vendor)
        assert conn.vendor == vendor


def test_dynamic_mock_connector_registration_and_api():
    class MockSwitchConnector(GenericReadOnlyConnector):
        vendor = "mockswitch"

    manifest = ConnectorManifest(
        vendor="mockswitch",
        display_name="MockSwitch",
        contract_version="2.0.0",
        min_agent_version="2.0.0",
        capabilities=["sys_info", "port_status"],
        supported_transports=["https"],
        config_schema={
            "type": "object",
            "properties": {
                "verify_tls": {"type": "boolean", "default": True},
                "timeout_sec": {"type": "integer", "default": 15, "minimum": 1, "maximum": 120},
            },
        },
        credential_schema={"type": "object", "properties": {"api_token": {"type": "string", "format": "password"}}},
        factory=MockSwitchConnector,
    )
    connector_registry.register(manifest)
    try:
        res = client.get("/api/integration-sdk/connectors")
        assert res.status_code == 200
        vendors = {c["vendor"]: c for c in res.json()["connectors"]}
        assert "mockswitch" in vendors
        assert vendors["mockswitch"]["config_schema"]["properties"]["timeout_sec"]["default"] == 15

        created = client.post(
            "/api/integration-sdk/connections",
            json={
                "name": f"Lab MockSwitch {uuid4().hex[:8]}",
                "vendor": "mockswitch",
                "host": "192.0.2.55",
                "mock_mode": True,
                "config": {"verify_tls": True, "timeout_sec": 20},
            },
        )
        assert created.status_code == 201, created.text
        conn = created.json()["connection"]
        assert conn["vendor"] == "mockswitch"
        assert conn["contract_version"] == "2.0.0"
        assert conn["circuit_breaker"]["state"] == "closed"

        diag = client.post(f"/api/integration-sdk/connections/{conn['id']}/diagnose")
        assert diag.status_code == 200
        assert diag.json()["contract_version"] == "2.0.0"
        assert diag.json()["circuit_breaker"]["state"] == "closed"

        collected = client.post(f"/api/integration-sdk/connections/{conn['id']}/collect", json={})
        assert collected.status_code == 200
        assert collected.json()["run"]["status"] == "completed"
    finally:
        connector_registry.unregister("mockswitch")
        circuit_breaker.reset()
        connector_rate_limiter.reset()


def test_agent_capability_negotiation_backward_compatible():
    manifest = connector_registry.get_manifest("mikrotik")
    assert manifest is not None

    # Legacy v2.0-v2.2 agent without capabilities_json must remain compatible
    ok_legacy, reason_legacy = negotiate_agent_capabilities("2.1.0", None, manifest)
    assert ok_legacy is True
    assert reason_legacy is None

    # Too-old agent version fails cleanly
    ok_old, reason_old = negotiate_agent_capabilities("1.9.0", {}, manifest)
    assert ok_old is False
    assert "1.9.0" in (reason_old or "")

    # Agent advertising explicit supported_connectors that omits mikrotik is rejected
    ok_missing, reason_missing = negotiate_agent_capabilities(
        "2.3.0", {"supported_connectors": ["snmp"], "sdk_contract_versions": ["2.0.0"]}, manifest
    )
    assert ok_missing is False
    assert "mikrotik" in (reason_missing or "")

    # Agent advertising matching connector & contract major version succeeds
    ok_v23, reason_v23 = negotiate_agent_capabilities(
        "2.3.0", {"supported_connectors": ["mikrotik", "origo"], "sdk_contract_versions": ["2.0.0"]}, manifest
    )
    assert ok_v23 is True
    assert reason_v23 is None


def test_circuit_breaker_and_rate_limiter():
    cb = ConnectorCircuitBreaker(failure_threshold=2, recovery_seconds=30)
    t0 = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
    assert cb.allow_request(1, now=t0) == (True, "closed")
    assert cb.record_failure(1, now=t0) == "closed"
    assert cb.record_failure(1, now=t0) == "open"
    assert cb.allow_request(1, now=t0 + timedelta(seconds=10)) == (False, "open")
    assert cb.allow_request(1, now=t0 + timedelta(seconds=31)) == (True, "half_open")
    cb.record_success(1)
    assert cb.status(1)["state"] == "closed"

    rl = ConnectorRateLimiter(max_per_minute=2)
    assert rl.check_and_record(7, now=t0) == (True, 1)
    assert rl.check_and_record(7, now=t0 + timedelta(seconds=5)) == (True, 2)
    assert rl.check_and_record(7, now=t0 + timedelta(seconds=10)) == (False, 2)
    assert rl.check_and_record(7, now=t0 + timedelta(seconds=65)) == (True, 1)


def test_unsupported_vendor_rejected():
    res = client.post(
        "/api/integration-sdk/connections",
        json={"name": "Bad Vendor", "vendor": "nonexistent_vendor", "host": "192.0.2.99", "mock_mode": True},
    )
    assert res.status_code == 422
