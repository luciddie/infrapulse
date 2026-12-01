#!/usr/bin/env python3
"""Validate saved Terraform plan JSON and live Docker collision boundaries."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docker_guard  # noqa: E402


APPROVED_PAIRS = {
    ("infrapulse-terraform", "local"),
    ("infrapulse-terraform-ci", "ci"),
}
VOLUME_COMPONENTS = ("postgres", "prometheus", "grafana", "alertmanager")
EXPECTED_PROVIDER = "registry.terraform.io/kreuzwerker/docker"
CRITICAL_AFTER_KEYS = ("name", "driver", "labels", "internal", "attachable", "driver_opts")


def expected_addresses() -> set[str]:
    addrs = {"module.docker_infrastructure.docker_network.this"}
    for comp in VOLUME_COMPONENTS:
        addrs.add(f'module.docker_infrastructure.docker_volume.this["{comp}"]')
    return addrs


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate a saved Terraform plan.")
    parser.add_argument("--plan-file", help="Path to binary .tfplan file (inspected via terraform show -json)")
    parser.add_argument("--plan-json", help="Path to pre-rendered plan JSON file")
    parser.add_argument("--workdir", default=".", help="Terraform working directory for terraform show -json")
    parser.add_argument("--mode", required=True, choices=["initial", "noop", "drift-recovery", "destroy"])
    parser.add_argument("--project-name", required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--check-live-collisions", action="store_true")
    return parser.parse_args()


def load_plan_json(args: argparse.Namespace) -> dict:
    if args.plan_json:
        try:
            return json.loads(Path(args.plan_json).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"Malformed plan JSON: {exc}") from exc
    if not args.plan_file:
        raise SystemExit("Either --plan-file or --plan-json is required.")
    res = subprocess.run(
        ["terraform", "show", "-json", args.plan_file],
        cwd=args.workdir,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise SystemExit(f"terraform show -json failed: {res.stderr.strip()}")
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Malformed JSON from terraform show -json: {exc}") from exc


def extract_labels(values: dict) -> dict[str, str]:
    raw = values.get("labels") or []
    out: dict[str, str] = {}
    for item in raw:
        if isinstance(item, dict) and "label" in item and "value" in item:
            out[str(item["label"])] = str(item["value"])
    return out


def has_unknown(val: object) -> bool:
    if val is True:
        return True
    if isinstance(val, dict):
        return any(has_unknown(v) for v in val.values())
    if isinstance(val, list):
        return any(has_unknown(v) for v in val)
    return False


def check_live_collisions(project_name: str) -> None:
    try:
        docker_guard.verify_docker_daemon()
        if docker_guard.inspect_network(f"{project_name}_net") is not None:
            raise SystemExit(f"Collision: Docker network '{project_name}_net' already exists outside Terraform state.")
        for comp in VOLUME_COMPONENTS:
            vol_name = f"{project_name}_{comp}_data"
            if docker_guard.inspect_volume(vol_name) is not None:
                raise SystemExit(f"Collision: Docker volume '{vol_name}' already exists outside Terraform state.")
    except docker_guard.DockerGuardError as exc:
        raise SystemExit(f"Docker collision preflight failed closed: {exc}") from exc


def validate_plan_data(plan: dict, mode: str, project_name: str, environment: str) -> None:
    if (project_name, environment) not in APPROVED_PAIRS:
        raise SystemExit(f"Rejected unapproved project/environment pair: ({project_name!r}, {environment!r})")

    if plan.get("errored"):
        raise SystemExit("Refusing errored Terraform plan.")

    # Validate provider configuration endpoint when configuration block is present
    prov_cfg = ((plan.get("configuration") or {}).get("provider_config") or {}).get("docker")
    if isinstance(prov_cfg, dict):
        host_expr = ((prov_cfg.get("expressions") or {}).get("host") or {})
        if "constant_value" in host_expr and host_expr["constant_value"] != docker_guard.EXPECTED_DOCKER_HOST:
            raise SystemExit(f"Unexpected provider host in plan configuration: {host_expr['constant_value']!r}")

    changes = plan.get("resource_changes")
    if not isinstance(changes, list):
        raise SystemExit("Plan missing resource_changes list.")

    seen_addrs: set[str] = set()
    expected = expected_addresses()

    expected_names = {
        "module.docker_infrastructure.docker_network.this": ("docker_network", f"{project_name}_net"),
    }
    for comp in VOLUME_COMPONENTS:
        expected_names[f'module.docker_infrastructure.docker_volume.this["{comp}"]'] = (
            "docker_volume",
            f"{project_name}_{comp}_data",
        )

    created_in_drift = 0
    for rc in changes:
        addr = rc.get("address", "")
        if addr in seen_addrs:
            raise SystemExit(f"Duplicate resource address in plan: {addr!r}")
        if addr not in expected:
            raise SystemExit(f"Unexpected resource address in plan: {addr!r}")
        if rc.get("provider_name") != EXPECTED_PROVIDER:
            raise SystemExit(f"Unexpected provider {rc.get('provider_name')!r} for {addr}")

        exp_type, exp_name = expected_names[addr]
        if rc.get("type") != exp_type:
            raise SystemExit(f"Unexpected type {rc.get('type')!r} for {addr} (expected {exp_type!r})")

        change = rc.get("change") or {}
        actions = change.get("actions") or []
        seen_addrs.add(addr)

        if mode == "initial":
            if actions != ["create"]:
                raise SystemExit(f"Initial mode requires ['create'] for {addr}, got {actions}")
        elif mode == "noop":
            if actions != ["no-op"]:
                raise SystemExit(f"No-op mode requires ['no-op'] for {addr}, got {actions}")
        elif mode == "drift-recovery":
            if addr == "module.docker_infrastructure.docker_network.this":
                if actions != ["create"]:
                    raise SystemExit(f"Drift recovery expects ['create'] for network, got {actions}")
                created_in_drift += 1
            elif actions != ["no-op"]:
                raise SystemExit(f"Drift recovery must not modify {addr}: got {actions}")
        elif mode == "destroy":
            if actions != ["delete"]:
                raise SystemExit(f"Destroy mode requires ['delete'] for {addr}, got {actions}")

        if mode != "destroy":
            unknowns = change.get("after_unknown") or {}
            for key in CRITICAL_AFTER_KEYS:
                if has_unknown(unknowns.get(key)):
                    raise SystemExit(f"Unknown value in security-critical attribute {key!r} for {addr}")

        target_values = change.get("before") if mode == "destroy" else change.get("after")
        if not isinstance(target_values, dict):
            raise SystemExit(f"Missing planned values for {addr}")

        if target_values.get("name") != exp_name:
            raise SystemExit(f"Resource {addr} name {target_values.get('name')!r} != expected {exp_name!r}")

        if exp_type == "docker_network":
            if target_values.get("driver") != "bridge":
                raise SystemExit(f"Network {addr} driver {target_values.get('driver')!r} != 'bridge'")
            if target_values.get("internal") not in (False, None):
                raise SystemExit(f"Network {addr} must not set internal=true")
            if target_values.get("attachable") not in (False, None):
                raise SystemExit(f"Network {addr} must not set attachable=true")
            net_opts = target_values.get("options") or {}
            if not isinstance(net_opts, dict) or not set(net_opts.keys()).issubset(
                {"com.docker.network.enable_ipv4", "com.docker.network.enable_ipv6"}
            ):
                raise SystemExit(f"Network {addr} has unexpected driver options: {net_opts!r}")
        else:
            if target_values.get("driver") != "local":
                raise SystemExit(f"Volume {addr} driver {target_values.get('driver')!r} != 'local'")
            if target_values.get("driver_opts"):
                raise SystemExit(f"Volume {addr} must not set driver_opts: {target_values.get('driver_opts')!r}")

        labels = extract_labels(target_values)
        req_labels = {
            "managed_by": "terraform",
            "project": project_name,
            "environment": environment,
            "stage": "16",
        }
        for k, v in req_labels.items():
            if labels.get(k) != v:
                raise SystemExit(f"Resource {addr} label {k}={labels.get(k)!r} != {v!r}")

    if seen_addrs != expected:
        raise SystemExit(f"Plan resource set mismatch: missing={sorted(expected - seen_addrs)}")
    if mode == "drift-recovery" and created_in_drift != 1:
        raise SystemExit("Drift recovery plan must recreate exactly 1 network.")


def main() -> int:
    args = parse_args()
    if args.check_live_collisions:
        check_live_collisions(args.project_name)
    plan = load_plan_json(args)
    validate_plan_data(plan, args.mode, args.project_name, args.environment)
    print(f"PLAN_VALIDATION_OK: mode={args.mode} project={args.project_name} resources=5")
    return 0


if __name__ == "__main__":
    sys.exit(main())
