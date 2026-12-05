# Active Network Probes — PR-B

Active diagnostics is independent of scheduled monitoring. It does not update
inventory, monitoring history, incident state or notification queues.

## Authorization
- Disabled by default (ACTIVE_DIAGNOSTICS_ENABLED).
- Enabling requires API authentication and an enabled nonempty network policy.
- Request identifies one existing device UUID and either ICMP or one enabled
  configured service ID belonging to that device. Explicit confirmation required.
- No caller-supplied host, port, URL, shell command, timeout or source interface.
- Resolve a canonical IPv4 target from inventory; deny unspecified, loopback,
  multicast, link-local and reserved addresses. Apply configured CIDR policy.
- HTTP URL must have a literal matching IPv4 host, HTTP(S) scheme, no credentials,
  no fragment, no query string, no proxy and no redirects. TLS verification stays
  enabled. Do not fetch response bodies or expose URLs, headers or raw exceptions.
- Recheck device UUID/IP and selected service configuration before dispatch and
  after completion. A changed target invalidates the result. A database check
  cannot establish physical identity or eliminate changes immediately after it.

## Execution
Reuse ping_host and check_tcp with canonical IPv4 input; cap TCP timeout at
three seconds. HTTP needs a separately reviewed bounded transport: existing
httpx phase timeouts do not guarantee an overall deadline. Initially keep HTTP
dispatch unavailable until that transport and tests are ready.
One probe per request, no subnet scans or batches. Use nonblocking admission
with a process-local bounded semaphore and fixed request budget; do not imply
a cluster-wide concurrency or rate guarantee. No queued execution or retries.
Return sanitized typed observations with timestamps and explicit unknown state.
No persistence until PR-D. No automatic remediation.

## Verification
Test disabled and unauthenticated requests, invalid and out-of-scope targets,
cross-device and disabled services, changed identity, bounded admission,
sanitized errors and unchanged monitoring state. Mock every network operation
in tests. Do not contact production equipment. Validate deployment defaults
and document multi-worker limitations before enabling this feature.
