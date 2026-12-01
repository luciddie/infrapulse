#!/usr/bin/env bash
# Install pinned HashiCorp Terraform CLI with strict PGP fingerprint + signature + SHA256SUMS verification.

set -euo pipefail

VER="${1:-1.17.2}"
TARGET_DIR="${2:-$HOME/.local/bin}"
EXPECTED_FPR="C874011F0AB405110D02105534365D9472D7468F"
ARCHIVE_NAME="terraform_${VER}_linux_amd64.zip"
BASE_URL="https://releases.hashicorp.com/terraform/${VER}"

WORK="$(mktemp -d)"
GNUPGHOME="${WORK}/gnupg"
mkdir -p "${GNUPGHOME}" "${TARGET_DIR}"
chmod 700 "${WORK}" "${GNUPGHOME}"
export GNUPGHOME

trap 'rm -rf "${WORK}"' EXIT

curl -fsSL -o "${WORK}/hashicorp.asc" https://www.hashicorp.com/.well-known/pgp-key.txt
gpg --batch --import "${WORK}/hashicorp.asc"
gpg --with-colons --fingerprint | awk -F: '/^fpr:/ {print $10}' | grep -qx "${EXPECTED_FPR}"

curl -fsSL -o "${WORK}/${ARCHIVE_NAME}" "${BASE_URL}/${ARCHIVE_NAME}"
curl -fsSL -o "${WORK}/terraform_${VER}_SHA256SUMS" "${BASE_URL}/terraform_${VER}_SHA256SUMS"
curl -fsSL -o "${WORK}/terraform_${VER}_SHA256SUMS.sig" "${BASE_URL}/terraform_${VER}_SHA256SUMS.sig"

# Bind signature verification directly to the pinned primary fingerprint
STATUS_OUT="$(gpg --batch --status-fd 1 --verify "${WORK}/terraform_${VER}_SHA256SUMS.sig" "${WORK}/terraform_${VER}_SHA256SUMS")"
if ! printf '%s\n' "${STATUS_OUT}" | grep -Eq "^\[GNUPG:\] VALIDSIG [0-9A-F]{40} .* ${EXPECTED_FPR}$"; then
    echo "GPG signature is not bound to pinned HashiCorp primary fingerprint ${EXPECTED_FPR}." >&2
    exit 1
fi

# Verify exactly one matching checksum entry for the Linux amd64 archive
MATCH_COUNT="$(grep -Ec "^[0-9a-f]{64}  ${ARCHIVE_NAME}$" "${WORK}/terraform_${VER}_SHA256SUMS" || true)"
if [[ "${MATCH_COUNT}" -ne 1 ]]; then
    echo "Expected exactly 1 checksum entry for ${ARCHIVE_NAME}, found ${MATCH_COUNT}." >&2
    exit 1
fi
(cd "${WORK}" && grep -E "^[0-9a-f]{64}  ${ARCHIVE_NAME}$" "terraform_${VER}_SHA256SUMS" | sha256sum -c -)

python3 -c "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extract('terraform', sys.argv[2])" "${WORK}/${ARCHIVE_NAME}" "${TARGET_DIR}"
chmod 755 "${TARGET_DIR}/terraform"
"${TARGET_DIR}/terraform" version
