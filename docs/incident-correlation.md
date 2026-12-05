# Incident correlation

GET /api/diagnostics/devices/{device_uid}/correlation returns deterministic
hypotheses derived from a single passive evidence snapshot. API authentication
must be enabled and a valid API key supplied. Responses are not cacheable.

## Rules

- Fresh failed ICMP and successful enabled service: possible ICMP filtering.
- Fresh successful ICMP and failed enabled service: possible service issue.
- Fresh interface with admin up and operational down: possible interface issue.
- Open incidents from distinct categories with recent, nearby start times:
  possible concurrent incidents, not proof of a shared cause.

Observations must be fresh (up to 300 seconds); health and service observations
must be within 60 seconds of each other. Incident starts must be within the last
300 seconds and within 60 seconds of each other. Future timestamps are excluded.
At most 16 hypotheses are returned in deterministic order. The truncated flag
indicates omitted hypotheses or truncated relevant source collections.

Each hypothesis includes evidence references, alternative explanations,
limitations, and root_cause_confirmed=false. Legacy target identity and forwarding
paths are not verified. Missing evidence is reported separately. An empty
hypothesis list does not establish that a device is healthy.

The endpoint performs no active probes, external AI calls, or monitoring writes.
HTTP errors: 401 invalid/missing API key, 403 authentication disabled, 404 unknown
device, 422 malformed UUID, 503 unavailable diagnostic evidence.
