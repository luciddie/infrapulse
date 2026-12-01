#!/usr/bin/env bash
set -euo pipefail

# Verify an immutable GHCR InfraPulse release against SLSA provenance and SPDX SBOM attestations.
# Usage: bash k8s/scripts/verify_release.sh <image_ref_with_digest> [expected_commit]

IMAGE_REF="${1:-}"
EXPECTED_COMMIT="${2:-}"

TRUSTED_REPO="luciddie/infrapulse"
TRUSTED_SIGNER_WORKFLOW="luciddie/infrapulse/.github/workflows/ci.yml"
TRUSTED_SOURCE_REF="refs/heads/main"

if [[ -z "${IMAGE_REF}" ]]; then
  echo "ERROR: Usage: $0 <ghcr.io/luciddie/infrapulse@sha256:...> [expected_commit]" >&2
  exit 1
fi

if ! printf '%s' "${IMAGE_REF}" | grep -Eq '^ghcr\.io/luciddie/infrapulse@sha256:[0-9a-f]{64}$'; then
  echo "ERROR: Image reference must use an immutable sha256 digest: '${IMAGE_REF}'" >&2
  exit 1
fi

if ! command -v gh >/dev/null 2>&1; then
  echo "ERROR: gh CLI is required for attestation verification." >&2
  exit 1
fi

echo "Verifying SLSA provenance attestation for ${IMAGE_REF}..."
PROV_JSON="$(timeout 30 gh attestation verify "oci://${IMAGE_REF}" \
  --repo "${TRUSTED_REPO}" \
  --signer-workflow "${TRUSTED_SIGNER_WORKFLOW}" \
  --source-ref "${TRUSTED_SOURCE_REF}" \
  --predicate-type "https://slsa.dev/provenance/v1" \
  --format json)"

echo "Verifying SPDX SBOM attestation for ${IMAGE_REF}..."
timeout 30 gh attestation verify "oci://${IMAGE_REF}" \
  --repo "${TRUSTED_REPO}" \
  --signer-workflow "${TRUSTED_SIGNER_WORKFLOW}" \
  --source-ref "${TRUSTED_SOURCE_REF}" \
  --predicate-type "https://spdx.dev/Document" \
  --format json >/dev/null

SOURCE_COMMIT="$(printf '%s' "${PROV_JSON}" | python3 -c '
import json, sys
items = json.load(sys.stdin)
commit = ""
if isinstance(items, list) and items:
    stmt = items[0].get("verificationResult", {}).get("statement", {})
    deps = stmt.get("predicate", {}).get("buildDefinition", {}).get("resolvedDependencies", [])
    for dep in deps:
        dig = dep.get("digest", {})
        if "gitCommit" in dig:
            commit = dig["gitCommit"]
            break
print(commit)
')"

if [[ -z "${SOURCE_COMMIT}" ]]; then
  echo "ERROR: Could not extract gitCommit from SLSA provenance." >&2
  exit 1
fi

if [[ -n "${EXPECTED_COMMIT}" && "${SOURCE_COMMIT}" != "${EXPECTED_COMMIT}" ]]; then
  echo "ERROR: Provenance commit '${SOURCE_COMMIT}' != expected '${EXPECTED_COMMIT}'." >&2
  exit 1
fi

echo "Verified GHCR release ${IMAGE_REF} (source commit: ${SOURCE_COMMIT})."
