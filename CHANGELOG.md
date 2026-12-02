# Changelog

## Unreleased

## 1.2.0 - Obsidian Reliability and UX

- Preserve submitted scan state across navigation, select a server interface and retry unavailable status.
- Bound API requests with timeouts; require explicit acknowledgement of uncertain scan outcomes.
- Filter and sort loaded inventory, with client-side pagination and explicit subset limits.
- Extended device inspector and links to recorded health checks.
- Completed scan results, recorded check latency charts and incident status filters.
- Responsive layout refinements and expanded Playwright regression suite.


## 1.1.0 - Obsidian

- React and TypeScript workspace with seven sections, responsive inventory and authorized discovery.
- Optional loopback Docker Compose UI and opt-in Helm deployment.
- Same-origin Nginx API proxy, in-memory API key and read-only non-root runtime.
- Browser tests, isolated container smoke tests and Trivy vulnerability gate.
- Patched Nginx 1.30.8 runtime and removal of unused modules.
- Commit-addressed frontend container publication from the tested image.
- Live lab screenshots and setup documentation.

## 1.0.0

- Optional API key authentication for REST API routes.
- IPv4 network allowlist for discovery and scheduled/manual probes.
- Configuration validation, security-denial logging and CLI option fixes.
- Protected Compose integration test and Helm security schema validation.
- Portfolio README, architecture, delivery and demonstration documentation.

## Earlier development milestones

- Network discovery, PostgreSQL inventory, scan history and REST API.
- ICMP/TCP/HTTP monitoring, analytics, incidents and Telegram notifications.
- Prometheus, Grafana, Alertmanager and non-root container image.
- CI/CD with image identity checks, Trivy, SPDX SBOM and provenance.
- Digest-pinned Compose deployment, backup and conservative rollback.
- Ansible configuration management and Terraform isolated resources.
- Kind/Helm staged deployment, persistent storage and resilience tests.

These are development milestones, not previously tagged releases.
