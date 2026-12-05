# InfraPulse v1.8.0 — Network Diagnostics & Intelligence

## Objective
Turn existing inventory, health and service checks, topology evidence, port incidents,
configuration drift and maintenance state into actionable operator diagnostics.
The baseline is v1.7.0 (33e47045a99869c205a2a265c9854b964001a12d).

## Roadmap
| PR | Scope | Acceptance |
| --- | --- | --- |
| A | Diagnostic contracts and passive evidence | Typed bounded evidence, stable device UUID, freshness and unknown states, API authentication |
| B | Operator-triggered network probes | Explicit authorized target, ICMP and configured TCP/HTTP checks only initially, timeout and concurrency limits, no arbitrary commands |
| C | Incident correlation | Deterministic evidence-based hypotheses, alternative explanations, missing evidence, no asserted root cause from correlation |
| D | Diagnostic history | Bounded metadata-only run records, transactional lifecycle, restart recovery, pagination, migration tests |
| E | Obsidian diagnostics workspace | Evidence timeline, operator-selected target, explicit probe confirmation, accessible result panels |
| F | Network operations overview | Freshness-aware device/service/port summaries, maintenance context, no inferred end-to-end availability |
| G | Release hardening | Security tests, migrations, isolated E2E, documentation, all six CI workflows and verified GHCR release |

## Design boundaries
Passive analysis is the initial deliverable and performs no network I/O.
Read-only evidence is derived from existing observations, not synthesized live results.
Use stable device UUIDs and current inventory identity; distinguish historical IP reuse.
Limit queries and returned evidence; preserve timestamps, provenance and unknown values.
Require API authentication even when general lab authentication is disabled.
Active probes are independently opt-in, use existing network policy and explicit
operator authorization, and must validate the current target immediately before
dispatch. Do not execute arbitrary shell commands, accept arbitrary URLs, follow
redirects to unapproved targets, scan external networks, or store credentials.
No automatic remediation, device configuration changes or production probes.
Existing monitoring and collection continue independently.

## Evidence model (proposed)
A diagnostic response includes device identity, observed_at, coverage, typed evidence,
and bounded hypotheses with evidence references and missing prerequisites.
Hypotheses distinguish observed facts from possible explanations. For example,
ICMP failure alone does not establish a device outage; successful service checks
may suggest ICMP filtering, provided both observations are recent and comparable.
Stale or absent data yields unknown rather than healthy or failed.
Maintenance explains notification handling, not underlying availability.
Topology observations are not proof of forwarding paths.

## Validation
Use disposable PostgreSQL, synthetic devices in documentation address ranges,
mocked network probes and browser fixtures. Test auth denial, target identity
changes, stale/missing evidence, conflicting observations, concurrency and timeouts.
Do not claim hardware interoperability or production performance from CI.
Each PR requires all six existing workflows before merge. Release only after
main CI and image publication verification.

This document is a proposal; implementation details and thresholds require review
against actual models and existing consumers during PR A.
