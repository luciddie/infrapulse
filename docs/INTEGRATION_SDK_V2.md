# InfraPulse Integration SDK v2

`Integration SDK v2` provides a centralized `ConnectorRegistry` (`app/integrations/registry.py`) with versioned connector contracts, declarative JSON Schema UI forms, per-connection circuit breaking, rate limiting, and backward-compatible agent capability negotiation.

## 1. Contract Versioning & Manifests

Every connector registers a `ConnectorManifest`:
- `vendor`: unique vendor identifier (e.g., `mikrotik`, `origo`, `cudy`, `snmp`, `lldp`, `fdb`, `generic`).
- `contract_version`: semantic version (`2.0.0`). Major version compatibility is checked during agent negotiation.
- `min_agent_version`: minimum Windows Network Agent version required.
- `config_schema` & `credential_schema`: declarative JSON Schema objects used by `IntegrationCenterPanel` (`GET /api/integration-sdk/connectors`) to dynamically render configuration fields without frontend code changes.

## 2. Circuit Breaker, Rate Limiting & Diagnostics

- **Circuit Breaker (`ConnectorCircuitBreaker`)**: tracks consecutive collection failures per connection (`failure_threshold=3`, `recovery_seconds=60`), transitioning `closed -> open -> half_open`.
- **Rate Limiter (`ConnectorRateLimiter`)**: enforces a sliding 60-second collection cap per connection.
- **Agent Negotiation (`negotiate_agent_capabilities`)**: validates `agent_version`, `supported_connectors`, and `sdk_contract_versions` while remaining compatible with v2.0–v2.2 agents that do not advertise `supported_connectors`.

## 3. Reference Mock Connector Example

```python
from app.integrations.registry import ConnectorManifest, connector_registry
from app.integrations.sdk import CollectionResult, IntegrationConnector, NormalizedObservation

class MockSwitchConnector(IntegrationConnector):
    vendor = "mock_switch"

    def validate_connection(self, config, credentials):
        return (True, None) if config.get("host") else (False, None)

    def discover_capabilities(self, config, credentials):
        return ["fdb", "lldp_neighbors"]

    def collect_readonly(self, *, host, config, credentials, agent_id=None):
        obs = NormalizedObservation(
            kind="lldp_neighbor",
            source_vendor=self.vendor,
            source_host=host,
            observed_at="2026-12-22T00:00:00Z",
            provenance="sdk:mock_switch:synthetic",
            data={"local_port": "Gi1/0/1", "remote_system_name": "lab-ap-1"},
        )
        return CollectionResult(ok=True, observations=[obs])

connector_registry.register(
    ConnectorManifest(
        vendor="mock_switch",
        display_name="Mock Lab Switch",
        contract_version="2.0.0",
        min_agent_version="2.0.0",
        capabilities=["fdb", "lldp_neighbors"],
        supported_transports=["readonly"],
        config_schema={"type": "object", "properties": {"poll_fdb": {"type": "boolean", "title": "Poll FDB", "default": True}}},
        credential_schema={"type": "object", "properties": {}},
        factory=MockSwitchConnector,
    )
)
```
