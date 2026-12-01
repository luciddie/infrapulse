# CI/CD and release evidence

```mermaid
flowchart LR
    PR[Push or pull request] --> Tests[Python PostgreSQL tests]
    PR --> Prom[Prometheus rules]
    PR --> Build[Build image once]
    Build --> Archive[Image archive and checksum]
    Archive --> E2E[Container integration and security E2E]
    Archive --> Trivy[Trivy vulnerability gate]
    Archive --> SBOM[SPDX SBOM]
    Tests --> Gate[Main-only publication gate]
    Prom --> Gate
    E2E --> Gate
    Trivy --> Gate
    SBOM --> Gate
    Gate --> GHCR[GHCR immutable commit tag]
    GHCR --> Attest[Provenance and SBOM attestations]
    Attest --> Latest[Latest pointer if still main HEAD]
```

Separate required workflows validate deployment scripts, Ansible,
Terraform and Kubernetes. The main ruleset requires 16 distinct
status checks, a pull request and up-to-date checks. The publication
job is main-only; successful PR builds do not publish release images.

The tested image archive is checksum-verified before integration,
security scanning, SBOM generation and publication. Trivy blocks
fixable HIGH/CRITICAL vulnerabilities; inspect the full artifact for
unfixed findings. Publication uses restricted job permissions and
attestations bound to the registry manifest digest.

## Verified baseline

Main commit: `3ea4394839e633ed93b121d4abd93fdcb821cf43`

Image: `ghcr.io/luciddie/infrapulse@sha256:c656ea557e00805a74ce58ffad906b729e6ad372fc2d861445119090779e4f66`

All five post-merge workflows passed on this commit:

- [CI/CD](https://github.com/luciddie/infrapulse/actions/runs/46635653096)
- [Deployment](https://github.com/luciddie/infrapulse/actions/runs/46635653138)
- [Ansible](https://github.com/luciddie/infrapulse/actions/runs/46635653077)
- [Terraform](https://github.com/luciddie/infrapulse/actions/runs/46635653122)
- [Kubernetes](https://github.com/luciddie/infrapulse/actions/runs/46635653003)

The two attestations were independently verified with GitHub CLI:

```bash
REF=oci://ghcr.io/luciddie/infrapulse@sha256:c656ea557e00805a74ce58ffad906b729e6ad372fc2d861445119090779e4f66
SOURCE=3ea4394839e633ed93b121d4abd93fdcb821cf43
for PREDICATE in https://slsa.dev/provenance/v1 https://spdx.dev/Document; do
  gh attestation verify "$REF" --repo luciddie/infrapulse \
    --signer-workflow luciddie/infrapulse/.github/workflows/ci.yml \
    --source-ref refs/heads/main --source-digest "$SOURCE" \
    --predicate-type "$PREDICATE" || exit 1
done
```

This is historical evidence for the stated commit, not a rolling
latest-image claim. Re-verify any newly selected digest and source SHA.

## Deployment

The manual deployment workflow verifies the image before SSH.
The deployment engine locks operations, stops the application, backs up
PostgreSQL, migrates, validates health and publishes release metadata.
Rollback is automatic only where schema compatibility permits.
A schema-changing failure can require manual recovery.

See [operator runbook](deployment.md). The remote workflow requires
separate server and credential provisioning; no live remote deployment
is claimed.

## Release application image (1.0.0)

The Helm default points to the verified application image built from
main commit `1b75f193adda48ec910e5964eef6053726be8667`:

`ghcr.io/luciddie/infrapulse@sha256:da05c852dd3a499c4fd4312eaa733cdcf78a572f7fdeacd71816490c34777783`

Both SLSA provenance and SPDX SBOM attestations were independently
verified with the same repository, signer workflow and source-ref
constraints as above, substituting this digest and source commit.
All five main workflows passed:

- [CI/CD](https://github.com/luciddie/infrapulse/actions/runs/46641804764)
- [Deployment](https://github.com/luciddie/infrapulse/actions/runs/46641804791)
- [Ansible](https://github.com/luciddie/infrapulse/actions/runs/46641804813)
- [Terraform](https://github.com/luciddie/infrapulse/actions/runs/46641804710)
- [Kubernetes](https://github.com/luciddie/infrapulse/actions/runs/46641804722)

The chart pin is maintained separately from subsequent documentation
or chart-only commits to avoid a self-referential image digest.
