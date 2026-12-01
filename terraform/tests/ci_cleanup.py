#!/usr/bin/env python3
"""Narrowly scoped CI cleanup that deletes only resources owned by the current CI run."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docker_guard  # noqa: E402


VOLUME_COMPONENTS = ("postgres", "prometheus", "grafana", "alertmanager")
CI_PROJECT = "infrapulse-terraform-ci"
CI_ENV = "ci"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Clean up disposable CI Docker resources owned by a specific CI run.")
    parser.add_argument("--ci-run-id", required=True, help="GITHUB_RUN_ID owning the disposable CI resources")
    return parser.parse_args()


def is_owned_by_ci_run(labels: dict | None, ci_run_id: str) -> bool:
    lbl = labels or {}
    return (
        lbl.get("managed_by") == "terraform"
        and lbl.get("project") == CI_PROJECT
        and lbl.get("environment") == CI_ENV
        and lbl.get("stage") == "16"
        and lbl.get("ci_run_id") == ci_run_id
    )


def main() -> int:
    args = parse_args()
    docker_guard.verify_docker_daemon()

    net_name = f"{CI_PROJECT}_net"
    vol_names = [f"{CI_PROJECT}_{c}_data" for c in VOLUME_COMPONENTS]
    containers = docker_guard.inspect_all_containers()

    errors: list[str] = []

    net_data = docker_guard.inspect_network(net_name)
    if net_data is not None:
        if not is_owned_by_ci_run(net_data.get("Labels"), args.ci_run_id):
            print(f"Skipping network {net_name}: not owned by ci_run_id={args.ci_run_id}")
        elif net_data.get("Containers") or any(net_name in ((c.get("NetworkSettings") or {}).get("Networks") or {}) for c in containers):
            errors.append(f"Refusing cleanup of network {net_name}: referenced by containers")
        else:
            res = docker_guard.run_docker(["network", "rm", net_name])
            if res.returncode != 0:
                errors.append(f"Failed to remove network {net_name}: {res.stderr.strip()}")
            else:
                print(f"CI_CLEANUP_REMOVED_NETWORK: {net_name}")

    for vol_name in vol_names:
        vol_data = docker_guard.inspect_volume(vol_name)
        if vol_data is None:
            continue
        if not is_owned_by_ci_run(vol_data.get("Labels"), args.ci_run_id):
            print(f"Skipping volume {vol_name}: not owned by ci_run_id={args.ci_run_id}")
            continue
        in_use = any(
            m.get("Type") == "volume" and m.get("Name") == vol_name
            for c in containers
            for m in (c.get("Mounts") or [])
        )
        if in_use:
            errors.append(f"Refusing cleanup of volume {vol_name}: mounted by container")
            continue
        res = docker_guard.run_docker(["volume", "rm", vol_name])
        if res.returncode != 0:
            errors.append(f"Failed to remove volume {vol_name}: {res.stderr.strip()}")
        else:
            print(f"CI_CLEANUP_REMOVED_VOLUME: {vol_name}")

    if errors:
        raise SystemExit("; ".join(errors))
    print(f"CI_CLEANUP_OK: ci_run_id={args.ci_run_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
