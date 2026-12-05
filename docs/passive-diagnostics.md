# Passive Diagnostics

GET /api/diagnostics/devices/{device_uid} returns recorded evidence for an existing inventory UUID. API authentication must be enabled and a valid X-API-Key supplied. No network probes, configuration changes or database writes are performed.

## Response

- Current device UUID and IP address, snapshot observation time, mode passive and network_io false.
- Latest recorded ICMP check and up to 32 services (enabled first), with latest TCP/HTTP check per service.
- Up to 32 recorded open incidents per category (device, service, port), independently of the displayed service subset.
- Up to 32 interfaces and 32 neighbor observations, plus the latest collection run by completion time and ID for each of SNMP and RouterOS.
- Independent truncation flags where applicable. Empty lists mean no returned observations, not proof of health.

Freshness is fresh for ages from zero through 300 seconds inclusive, stale above 300 seconds, future for negative ages, missing when no check exists. Stale, future, missing and unrecognized check states are unknown. This fixed threshold does not automatically track monitoring or collection intervals. Neighbor expiration is separate from freshness.

Legacy checks do not capture the IP or service configuration at observation time. identity_verified is false. Open incidents do not prove current impact. Neighbor resolution references current inventory and is not proof of forwarding. Do not infer a root cause or current availability from these observations alone.

## Access and failure

401 for missing/invalid key, 403 if authentication is disabled, 404 for absent device, 422 for invalid UUID, 503 for handled database or normalization failures. Successful responses and handler-generated errors carry Cache-Control: no-store. This GET endpoint remains passive. See active-diagnostics.md for the separate opt-in POST endpoint. Existing global API rate limiting applies when enabled.

The repository uses a read-only repeatable-read transaction with a 3-second per-statement timeout and 500ms lock timeout. These are not an overall request deadline. The response omits raw errors, incident reason text, service URLs and configuration secrets. No migration is required.

## Verification

Run the repository's guarded disposable PostgreSQL test suite. Tests use synthetic documentation-range devices and do not require hardware access. See tests/test_diagnostics.py. This endpoint is a passive evidence foundation, not an active diagnostic or remediation system.
