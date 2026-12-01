#!/usr/bin/env python3
"""Fail-closed guarded Kind cluster teardown script for Stage 17."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from k8s_guard import (
    GuardError,
    assert_docker_inventory_preserved,
    snapshot_docker_inventory,
    validate_cluster_name,
    verify_docker_endpoint,
    verify_kind_node_container,
    verify_kubeconfig_and_context,
)


def destroy_cluster(
    cluster_name: str,
    kubeconfig_path: str,
    confirm_cluster_destroy: str,
    allow_ci: bool = False,
    runner=subprocess.run,
    expected_node_id: str = "",
) -> None:
    validate_cluster_name(cluster_name, allow_ci=allow_ci)
    if confirm_cluster_destroy != cluster_name:
        raise GuardError(
            f"Confirmation '{confirm_cluster_destroy}' does not match cluster '{cluster_name}'."
        )

    if not re.fullmatch(r"[0-9a-f]{64}", expected_node_id):
        raise GuardError("Exact approved node ID is required.")
    verify_docker_endpoint(runner=runner)
    verify_kubeconfig_and_context(
        kubeconfig_path=kubeconfig_path,
        expected_cluster=cluster_name,
        allow_ci=allow_ci,
        runner=runner,
    )
    node = verify_kind_node_container(cluster_name, allow_ci=allow_ci, runner=runner)
    inspect = runner(["docker", "inspect", node], capture_output=True, text=True, check=False)
    if inspect.returncode != 0:
        raise GuardError("Cannot inspect target node.")
    try:
        info = json.loads(inspect.stdout)[0]
        if info["Id"] != expected_node_id:
            raise GuardError("Node identity changed.")
        volumes = tuple(m["Name"] for m in info["Mounts"] if m["Type"] == "volume")
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise GuardError("Malformed node inspection.") from exc
    # Kind node volumes must not be shared by other containers.
    for volume in volumes:
        refs = runner(["docker", "ps", "-a", "--no-trunc", "--filter", f"volume={volume}", "--format", "{{.ID}}"],
                      capture_output=True, text=True, check=False)
        if refs.returncode != 0 or set(refs.stdout.split()) != {expected_node_id}:
            raise GuardError("Node volume ownership could not be established.")
    baseline = snapshot_docker_inventory(runner, node, volumes)

    proc = runner(
        ["kind", "delete", "cluster", "--name", cluster_name, "--kubeconfig", str(kubeconfig_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise GuardError(f"kind delete cluster failed: {proc.stderr.strip()}")

    assert_docker_inventory_preserved(baseline, runner=runner, exclude_volumes=volumes)
    remaining = runner(["docker", "ps", "-a", "--no-trunc", "--format", "{{.ID}}"], capture_output=True, text=True, check=False)
    if remaining.returncode != 0 or expected_node_id in remaining.stdout.split():
        raise GuardError("Target node removal not confirmed.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely destroy an approved Stage 17 Kind cluster.")
    parser.add_argument("--cluster-name", required=True)
    parser.add_argument("--kubeconfig", required=True)
    parser.add_argument("--confirm-cluster-destroy", required=True)
    parser.add_argument("--allow-ci", action="store_true")
    parser.add_argument("--expected-node-id", required=True)
    args = parser.parse_args()

    try:
        destroy_cluster(
            cluster_name=args.cluster_name,
            kubeconfig_path=args.kubeconfig,
            confirm_cluster_destroy=args.confirm_cluster_destroy,
            allow_ci=args.allow_ci,
            expected_node_id=args.expected_node_id,
        )
    except GuardError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    kc = Path(args.kubeconfig).expanduser()
    if kc.exists() and kc.stat().st_size == 0:
        kc.unlink()
    print(f"Safely destroyed Kind cluster '{args.cluster_name}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
