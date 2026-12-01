#!/usr/bin/env bash
set -euo pipefail

# Reusable SHA-256-verified installer for Kind and Helm (linux/amd64).
# Usage: bash k8s/tests/install_k8s_tools.sh [install_dir]

INSTALL_DIR="${1:-${HOME}/.local/bin}"

KIND_VERSION="v0.33.0"
KIND_SHA256="aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d"
KIND_URL="https://github.com/kubernetes-sigs/kind/releases/download/${KIND_VERSION}/kind-linux-amd64"
KIND_SUM_URL="${KIND_URL}.sha256sum"

HELM_VERSION="v4.3.2"
HELM_SHA256="d1c0278d46beab79582d7e50f5b3dc206944ba8e577cde618513fd07daa53983"
HELM_URL="https://get.helm.sh/helm-${HELM_VERSION}-linux-amd64.tar.gz"
HELM_SUM_URL="${HELM_URL}.sha256sum"

ARCH="$(uname -m)"
if [[ "${ARCH}" != "x86_64" ]]; then
  echo "ERROR: Unsupported architecture '${ARCH}'. Expected x86_64 (linux/amd64)." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

mkdir -p "${INSTALL_DIR}"

echo "=== Verifying kubectl ==="
if ! command -v kubectl >/dev/null 2>&1; then
  echo "ERROR: kubectl not found in PATH." >&2
  exit 1
fi
command -v kubectl
kubectl version --client

echo "=== Installing kind ${KIND_VERSION} ==="
curl -fsSL -o "${TMP_DIR}/kind-linux-amd64" "${KIND_URL}"
curl -fsSL -o "${TMP_DIR}/kind-linux-amd64.sha256sum" "${KIND_SUM_URL}"
REMOTE_KIND_SUM="$(awk '{print $1}' "${TMP_DIR}/kind-linux-amd64.sha256sum")"
if [[ "${REMOTE_KIND_SUM}" != "${KIND_SHA256}" ]]; then
  echo "ERROR: Remote kind checksum '${REMOTE_KIND_SUM}' does not match pinned '${KIND_SHA256}'." >&2
  exit 1
fi
printf '%s  %s\n' "${KIND_SHA256}" "${TMP_DIR}/kind-linux-amd64" | sha256sum -c -
install -m 0755 "${TMP_DIR}/kind-linux-amd64" "${INSTALL_DIR}/kind"

echo "=== Installing helm ${HELM_VERSION} ==="
curl -fsSL -o "${TMP_DIR}/helm.tar.gz" "${HELM_URL}"
curl -fsSL -o "${TMP_DIR}/helm.tar.gz.sha256sum" "${HELM_SUM_URL}"
REMOTE_HELM_SUM="$(awk '{print $1}' "${TMP_DIR}/helm.tar.gz.sha256sum")"
if [[ "${REMOTE_HELM_SUM}" != "${HELM_SHA256}" ]]; then
  echo "ERROR: Remote helm checksum '${REMOTE_HELM_SUM}' does not match pinned '${HELM_SHA256}'." >&2
  exit 1
fi
printf '%s  %s\n' "${HELM_SHA256}" "${TMP_DIR}/helm.tar.gz" | sha256sum -c -
tar -xzf "${TMP_DIR}/helm.tar.gz" -C "${TMP_DIR}"
install -m 0755 "${TMP_DIR}/linux-amd64/helm" "${INSTALL_DIR}/helm"

echo "=== Installed versions ==="
echo "kind: ${INSTALL_DIR}/kind"
"${INSTALL_DIR}/kind" version
echo "helm: ${INSTALL_DIR}/helm"
"${INSTALL_DIR}/helm" version
