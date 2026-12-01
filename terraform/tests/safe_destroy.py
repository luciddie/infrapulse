#!/usr/bin/env python3
"""Guarded destroy workflow for Stage 16 Terraform-managed Docker resources."""

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docker_guard  # noqa: E402
import validate_plan  # noqa: E402


VOLUME_COMPONENTS = ("postgres", "prometheus", "grafana", "alertmanager")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Safely destroy Stage 16 Terraform Docker resources.")
    parser.add_argument("--workdir", required=True, help="Terraform environment directory")
    parser.add_argument("--project-name", required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--destroy-plan", required=True, help="Path for saved destroy plan")
    parser.add_argument("--validator-script", required=True, help="Path to validate_plan.py")
    parser.add_argument("--use-existing-plan", action="store_true", help="Validate and apply an existing saved destroy plan")
    parser.add_argument("--expected-sha256", help="Expected 64-hex SHA-256 checksum of an existing saved destroy plan")
    parser.add_argument("--confirm-volume-destroy", action="store_true", help="Explicitly authorize volume deletion")
    parser.add_argument("--apply", action="store_true", help="Apply the validated saved destroy plan")
    return parser.parse_args()


def verify_labels(actual: dict | None, project_name: str, environment: str, label_ctx: str) -> None:
    labels = actual or {}
    expected = {
        "managed_by": "terraform",
        "project": project_name,
        "environment": environment,
        "stage": "16",
    }
    for k, v in expected.items():
        if labels.get(k) != v:
            raise SystemExit(f"{label_ctx} label {k}={labels.get(k)!r} != expected {v!r}")


def verify_state_and_live_resources(workdir: str, project_name: str, environment: str) -> str:
    state_list = subprocess.run(
        ["terraform", "state", "list"],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )
    if state_list.returncode != 0:
        raise SystemExit(f"terraform state list failed: {state_list.stderr.strip()}")
    actual_addrs = {line.strip() for line in state_list.stdout.splitlines() if line.strip()}
    expected_addrs = validate_plan.expected_addresses()
    if actual_addrs != expected_addrs:
        raise SystemExit(f"State resource set mismatch: actual={sorted(actual_addrs)} expected={sorted(expected_addrs)}")

    ident_res = subprocess.run(
        ["terraform", "output", "-raw", "environment_identity"],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )
    expected_ident = f"{project_name}:{environment}"
    if ident_res.returncode != 0 or ident_res.stdout.strip() != expected_ident:
        raise SystemExit(f"State environment_identity mismatch: got {ident_res.stdout.strip()!r}, expected {expected_ident!r}")

    net_id_res = subprocess.run(
        ["terraform", "output", "-raw", "network_id"],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )
    if net_id_res.returncode != 0:
        raise SystemExit(f"Failed to read network_id from Terraform state: {net_id_res.stderr.strip()}")
    expected_net_id = net_id_res.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_net_id):
        raise SystemExit(f"Invalid state network_id {expected_net_id!r}; expected 64-hex Docker ID.")

    try:
        docker_guard.verify_docker_daemon()
        net_name = f"{project_name}_net"
        net_data = docker_guard.inspect_network(net_name)
        if net_data is None:
            raise SystemExit(f"Expected live network {net_name!r} not found.")
        if net_data.get("Id") != expected_net_id:
            raise SystemExit(f"Live network {net_name!r} ID {net_data.get('Id')!r} != state {expected_net_id!r}")
        if net_data.get("Driver") != "bridge":
            raise SystemExit(f"Live network {net_name!r} driver {net_data.get('Driver')!r} != 'bridge'")
        verify_labels(net_data.get("Labels"), project_name, environment, f"Network {net_name}")
        if net_data.get("Containers"):
            raise SystemExit(f"Refusing destroy: containers attached to network {net_name}")

        vol_names = set()
        for comp in VOLUME_COMPONENTS:
            vol_name = f"{project_name}_{comp}_data"
            vol_names.add(vol_name)
            vol_data = docker_guard.inspect_volume(vol_name)
            if vol_data is None:
                raise SystemExit(f"Expected live volume {vol_name!r} not found.")
            if vol_data.get("Name") != vol_name:
                raise SystemExit(f"Live volume name {vol_data.get('Name')!r} != {vol_name!r}")
            if vol_data.get("Driver") != "local":
                raise SystemExit(f"Live volume {vol_name!r} driver {vol_data.get('Driver')!r} != 'local'")
            verify_labels(vol_data.get("Labels"), project_name, environment, f"Volume {vol_name}")

        for c in docker_guard.inspect_all_containers():
            cname = c.get("Name", "")
            nets = (c.get("NetworkSettings") or {}).get("Networks") or {}
            if net_name in nets:
                raise SystemExit(f"Refusing destroy: container {cname} references network {net_name}")
            for m in c.get("Mounts") or []:
                if m.get("Type") == "volume" and m.get("Name") in vol_names:
                    raise SystemExit(f"Refusing destroy: container {cname} mounts volume {m.get('Name')}")
    except docker_guard.DockerGuardError as exc:
        raise SystemExit(f"Docker safety inspection failed closed: {exc}") from exc

    return expected_net_id


def check_plan_checksum(plan_path: Path, expected_sha256: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise SystemExit(f"Invalid --expected-sha256 format: {expected_sha256!r}")
    if not plan_path.is_file():
        raise SystemExit(f"Expected existing destroy plan not found: {plan_path}")
    actual_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    if actual_sha != expected_sha256:
        raise SystemExit(f"Destroy plan SHA-256 {actual_sha} != expected {expected_sha256}")


def main() -> int:
    args = parse_args()
    if (args.project_name, args.environment) not in validate_plan.APPROVED_PAIRS:
        raise SystemExit(f"Rejected unapproved project/environment pair: ({args.project_name!r}, {args.environment!r})")
    if not args.confirm_volume_destroy:
        raise SystemExit("Refusing to delete data-bearing volumes without --confirm-volume-destroy.")

    if args.environment == "local" and args.apply:
        if not args.use_existing_plan or not args.expected_sha256:
            raise SystemExit(
                "Local destroy --apply requires --use-existing-plan and --expected-sha256 for reviewed plan integrity."
            )

    verify_state_and_live_resources(args.workdir, args.project_name, args.environment)

    plan_path = Path(args.destroy_plan)
    if args.use_existing_plan:
        if args.expected_sha256:
            check_plan_checksum(plan_path, args.expected_sha256)
        elif not plan_path.is_file():
            raise SystemExit(f"Expected existing destroy plan not found: {plan_path}")
    else:
        plan_res = subprocess.run(
            [
                "terraform",
                "plan",
                "-destroy",
                f"-var=project_name={args.project_name}",
                f"-var=environment={args.environment}",
                f"-out={args.destroy_plan}",
            ],
            cwd=args.workdir,
            capture_output=True,
            text=True,
            check=False,
        )
        if plan_res.returncode != 0:
            raise SystemExit(f"terraform plan -destroy failed: {plan_res.stderr.strip()}")

    val_res = subprocess.run(
        [
            sys.executable,
            args.validator_script,
            "--workdir",
            args.workdir,
            "--plan-file",
            args.destroy_plan,
            "--mode",
            "destroy",
            "--project-name",
            args.project_name,
            "--environment",
            args.environment,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if val_res.returncode != 0:
        raise SystemExit(f"Destroy plan validation failed: {val_res.stderr.strip()}")

    if args.apply:
        if args.expected_sha256:
            check_plan_checksum(plan_path, args.expected_sha256)
        verify_state_and_live_resources(args.workdir, args.project_name, args.environment)
        app_res = subprocess.run(
            ["terraform", "apply", args.destroy_plan],
            cwd=args.workdir,
            capture_output=True,
            text=True,
            check=False,
        )
        if app_res.returncode != 0:
            raise SystemExit(f"terraform apply destroy plan failed: {app_res.stderr.strip()}")
        print(app_res.stdout.strip())
        print(f"SAFE_DESTROY_APPLIED: {args.project_name}:{args.environment}")
    else:
        print(f"SAFE_DESTROY_PLAN_VALIDATED: {args.destroy_plan}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
