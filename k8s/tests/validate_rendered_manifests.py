#!/usr/bin/env python3
"""Render the InfraPulse Helm chart and validate restricted PSS and safety invariants."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k8s_guard import validate_rendered_manifests  # noqa: E402


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    chart_dir = repo_root / "charts" / "infrapulse"
    helm_bin = shutil.which("helm") or str(Path.home() / ".local" / "bin" / "helm")

    proc = subprocess.run(
        [helm_bin, "template", "infrapulse", str(chart_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(f"ERROR: helm template failed:\n{proc.stderr}", file=sys.stderr)
        return 1

    docs = [doc for doc in yaml.safe_load_all(proc.stdout) if doc]
    errors = validate_rendered_manifests(docs)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    def render(*args):
        return subprocess.run(
            [helm_bin, "template", "infrapulse", str(chart_dir), *args],
            capture_output=True, text=True, check=False,
        )

    secured = render("--set", "app.security.apiAuthEnabled=true",
                     "--set", "app.security.networkPolicyEnabled=true",
                     "--set-string", "app.security.allowedNetworks=192.0.2.0/24")
    assert secured.returncode == 0, "Protected chart failed to render"
    secured_docs = [doc for doc in yaml.safe_load_all(secured.stdout) if doc]
    assert not validate_rendered_manifests(secured_docs)
    for manifests, enabled in ((docs, False), (secured_docs, True)):
        deployment = next(doc for doc in manifests if doc["kind"] == "Deployment")
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        env = {item["name"]: item for item in container["env"]}
        assert env["API_AUTH_ENABLED"]["value"] == str(enabled).lower()
        assert env["NETWORK_POLICY_ENABLED"]["value"] == str(enabled).lower()
        if enabled:
            assert env["API_KEY"]["valueFrom"]["secretKeyRef"] == {
                "name": "infrapulse-api-key", "key": "API_KEY"}
            assert "value" not in env["API_KEY"]
            assert env["ALLOWED_NETWORKS"]["value"] == "192.0.2.0/24"
        else:
            assert "API_KEY" not in env
        assert all("API_KEY" not in (doc.get("data") or {}) for doc in manifests
                   if doc["kind"] == "ConfigMap")
    assert render("--set-string", "app.security.apiAuthEnabled=false").returncode != 0
    assert render("--set", "app.security.networkPolicyEnabled=true").returncode != 0
    print("Protected Helm render and invalid-value rejection: OK")
    print(f"Validated {len(docs)} rendered Kubernetes manifests cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
