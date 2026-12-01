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

    print(f"Validated {len(docs)} rendered Kubernetes manifests cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
