#!/usr/bin/env python3
"""Validate effective Docker Compose configuration and upstream consistency without printing secrets."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml


EXPECTED_SERVICES = {"postgres", "migrate", "app", "prometheus", "grafana", "alertmanager"}
EXPECTED_VOLUMES = {"postgres_data", "prometheus_data", "grafana_data", "alertmanager_data"}
SENSITIVE_ENV_PREFIXES = ("POSTGRES_PASSWORD", "GF_SECURITY_ADMIN_PASSWORD", "API_KEY", "TELEGRAM_", "DEPLOY_TELEGRAM_")
STRIPPED_INHERITED_VARS = {
    "POSTGRES_PASSWORD",
    "GF_SECURITY_ADMIN_PASSWORD",
    "ENVIRONMENT",
    "API_AUTH_ENABLED",
    "API_KEY",
    "NETWORK_POLICY_ENABLED",
    "ALLOWED_NETWORKS",
    "RATE_LIMIT_ENABLED",
    "RATE_LIMIT_REQUESTS",
    "RATE_LIMIT_WINDOW_SECONDS",
    "MONITORING_ENABLED",
    "MONITORING_INTERVAL",
    "MONITORING_WORKERS",
    "INCIDENT_FAILURE_THRESHOLD",
    "SERVICE_INCIDENT_FAILURE_THRESHOLD",
    "TELEGRAM_ENABLED",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "DEPLOY_TELEGRAM_ENABLED",
    "DEPLOY_TELEGRAM_BOT_TOKEN",
    "DEPLOY_TELEGRAM_CHAT_ID",
    "COMPOSE_PROJECT_NAME",
    "COMPOSE_FILE",
    "COMPOSE_PROFILES",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate InfraPulse effective Compose config.")
    parser.add_argument("--upstream-compose", required=True, help="Path to repo compose.yml")
    parser.add_argument("--deploy-root", required=True, help="Ansible deployment root or staging dir")
    parser.add_argument("--project-name", required=True, help="Expected Compose project name")
    parser.add_argument("--digest", default="sha256:" + ("0" * 64), help="Expected GHCR image digest")
    parser.add_argument("--port-app", type=int, required=True)
    parser.add_argument("--port-postgres", type=int, required=True)
    parser.add_argument("--port-prometheus", type=int, required=True)
    parser.add_argument("--port-grafana", type=int, required=True)
    parser.add_argument("--port-alertmanager", type=int, required=True)
    return parser.parse_args()


def normalize_ports(ports: list) -> list[tuple[str, int, int, str]]:
    out = []
    for p in ports or []:
        if isinstance(p, dict):
            host_ip = str(p.get("host_ip", ""))
            published = int(p.get("published", 0))
            target = int(p.get("target", 0))
            proto = str(p.get("protocol", "tcp")).lower()
            out.append((host_ip, published, target, proto))
        elif isinstance(p, str):
            proto = "tcp"
            raw = p
            if "/" in raw:
                raw, proto = raw.rsplit("/", 1)
                proto = proto.lower()
            parts = raw.split(":")
            if len(parts) == 3:
                out.append((parts[0], int(parts[1]), int(parts[2]), proto))
            elif len(parts) == 2:
                out.append(("", int(parts[0]), int(parts[1]), proto))
    return out


def redact_error(text: str) -> str:
    redacted = text
    for prefix in SENSITIVE_ENV_PREFIXES:
        redacted = re.sub(rf"{prefix}[^\s\"']*", f"{prefix}=<REDACTED>", redacted)
    return redacted


def check_upstream_consistency(upstream_path: Path, rendered_path: Path) -> None:
    upstream = yaml.safe_load(upstream_path.read_text(encoding="utf-8"))
    rendered = yaml.safe_load(rendered_path.read_text(encoding="utf-8"))

    up_svcs = upstream.get("services", {})
    rn_svcs = rendered.get("services", {})
    if set(up_svcs.keys()) != EXPECTED_SERVICES or set(rn_svcs.keys()) != EXPECTED_SERVICES:
        raise SystemExit(f"Service mismatch: upstream={sorted(up_svcs)} rendered={sorted(rn_svcs)}")

    for name, up_svc in up_svcs.items():
        rn_svc = rn_svcs[name]
        if "container_name" in rn_svc:
            raise SystemExit(f"Rendered service {name} must not define container_name")
        if up_svc.get("image") != rn_svc.get("image"):
            raise SystemExit(f"Image mismatch for {name}: {up_svc.get('image')} != {rn_svc.get('image')}")
        if up_svc.get("command") != rn_svc.get("command"):
            raise SystemExit(f"Command mismatch for {name}")
        up_env = set((up_svc.get("environment") or {}).keys())
        rn_env = set((rn_svc.get("environment") or {}).keys())
        if up_env != rn_env:
            raise SystemExit(f"Environment keys mismatch for {name}: {up_env ^ rn_env}")

    if set((upstream.get("volumes") or {}).keys()) != EXPECTED_VOLUMES or set((rendered.get("volumes") or {}).keys()) != EXPECTED_VOLUMES:
        raise SystemExit("Top-level volume keys mismatch against upstream compose.yml")


def check_env_file(env_file: Path) -> None:
    if not env_file.is_file():
        raise SystemExit(f"Missing .env file: {env_file}")
    kv: dict[str, str] = {}
    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        kv[k.strip()] = v.strip()

    if kv.get("TELEGRAM_ENABLED", "").lower() != "false":
        raise SystemExit(".env TELEGRAM_ENABLED must be false")
    if kv.get("TELEGRAM_BOT_TOKEN", "") != "" or kv.get("TELEGRAM_CHAT_ID", "") != "":
        raise SystemExit(".env TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be empty")
    if kv.get("DEPLOY_TELEGRAM_ENABLED", "false").lower() != "false":
        raise SystemExit(".env DEPLOY_TELEGRAM_ENABLED must be false")
    if kv.get("DEPLOY_TELEGRAM_BOT_TOKEN", "") != "" or kv.get("DEPLOY_TELEGRAM_CHAT_ID", "") != "":
        raise SystemExit(".env DEPLOY_TELEGRAM_BOT_TOKEN and DEPLOY_TELEGRAM_CHAT_ID must be empty")
    if kv.get("MONITORING_ENABLED", "").lower() != "false":
        raise SystemExit(".env MONITORING_ENABLED must be false")


def check_effective_config(args: argparse.Namespace) -> None:
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", args.digest):
        raise SystemExit(f"Invalid digest format: {args.digest!r}")

    deploy_root = Path(args.deploy_root).resolve()
    monitoring_root = (deploy_root / "monitoring").resolve()
    env_file = deploy_root / ".env"
    check_env_file(env_file)
    compose_base = deploy_root / "compose.yml"
    compose_deploy = deploy_root / "compose.deploy.yml"

    env = {k: v for k, v in os.environ.items() if k not in STRIPPED_INHERITED_VARS}
    env["INFRAPULSE_DIGEST"] = args.digest
    env["DEPLOY_TELEGRAM_ENABLED"] = "false"
    env["DEPLOY_TELEGRAM_BOT_TOKEN"] = ""
    env["DEPLOY_TELEGRAM_CHAT_ID"] = ""

    cmd = [
        "docker",
        "compose",
        "--project-name",
        args.project_name,
        "--env-file",
        str(env_file),
        "-f",
        str(compose_base),
        "-f",
        str(compose_deploy),
        "config",
        "--format",
        "json",
    ]
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise SystemExit(f"docker compose config failed (rc={res.returncode}): {redact_error(res.stderr.strip())}")

    cfg = json.loads(res.stdout)

    if cfg.get("name") != args.project_name:
        raise SystemExit(f"Project name {cfg.get('name')!r} != {args.project_name!r}")

    svcs = cfg.get("services", {})
    if set(svcs.keys()) != EXPECTED_SERVICES:
        raise SystemExit(f"Effective services {sorted(svcs)} != {sorted(EXPECTED_SERVICES)}")

    expected_image = f"ghcr.io/luciddie/infrapulse@{args.digest}"
    expected_ports = {
        "app": (args.port_app, 8000),
        "postgres": (args.port_postgres, 5432),
        "prometheus": (args.port_prometheus, 9090),
        "grafana": (args.port_grafana, 3000),
        "alertmanager": (args.port_alertmanager, 9093),
    }
    expected_mem = {
        "postgres": 256 * 1024 * 1024,
        "app": 256 * 1024 * 1024,
        "prometheus": 256 * 1024 * 1024,
        "grafana": 384 * 1024 * 1024,
        "alertmanager": 128 * 1024 * 1024,
    }
    expected_binds = {
        "prometheus": {
            ((monitoring_root / "prometheus" / "prometheus.yml").resolve(), "/etc/prometheus/prometheus.yml", True),
            ((monitoring_root / "prometheus" / "alerts.yml").resolve(), "/etc/prometheus/alerts.yml", True),
        },
        "grafana": {
            ((monitoring_root / "grafana" / "provisioning").resolve(), "/etc/grafana/provisioning", True),
            ((monitoring_root / "grafana" / "dashboards").resolve(), "/var/lib/grafana/dashboards", True),
        },
        "alertmanager": {
            ((monitoring_root / "alertmanager" / "alertmanager.yml").resolve(), "/etc/alertmanager/alertmanager.yml", True),
        },
    }

    seen_published_ports: set[int] = set()
    for name, svc in svcs.items():
        if svc.get("container_name"):
            raise SystemExit(f"Service {name} has explicit container_name: {svc.get('container_name')}")
        if svc.get("privileged"):
            raise SystemExit(f"Service {name} must not run privileged")
        if svc.get("network_mode"):
            raise SystemExit(f"Service {name} must not override network_mode: {svc.get('network_mode')}")
        if svc.get("pid"):
            raise SystemExit(f"Service {name} must not override pid namespace: {svc.get('pid')}")
        if svc.get("ipc"):
            raise SystemExit(f"Service {name} must not override ipc namespace: {svc.get('ipc')}")
        if svc.get("devices"):
            raise SystemExit(f"Service {name} must not mount host devices")
        if svc.get("cap_add"):
            raise SystemExit(f"Service {name} must not add Linux capabilities: {svc.get('cap_add')}")

        if name in ("app", "migrate"):
            if "build" in svc and svc["build"] is not None:
                raise SystemExit(f"Service {name} still defines build:")
            if svc.get("image") != expected_image:
                raise SystemExit(f"Service {name} image {svc.get('image')!r} != {expected_image!r}")

        ports = normalize_ports(svc.get("ports", []))
        if name in expected_ports:
            exp_pub, exp_tgt = expected_ports[name]
            if ports != [("127.0.0.1", exp_pub, exp_tgt, "tcp")]:
                raise SystemExit(f"Service {name} ports {ports} != [('127.0.0.1', {exp_pub}, {exp_tgt}, 'tcp')]")
            if exp_pub in seen_published_ports:
                raise SystemExit(f"Duplicate published port {exp_pub}")
            seen_published_ports.add(exp_pub)
        elif ports:
            raise SystemExit(f"Service {name} unexpectedly publishes ports: {ports}")

        if name in expected_mem:
            mem_limit = int(svc.get("mem_limit") or 0)
            if mem_limit != expected_mem[name]:
                raise SystemExit(f"Service {name} mem_limit {mem_limit!r} != {expected_mem[name]!r}")

        actual_binds = set()
        for vol in svc.get("volumes", []):
            if vol.get("type") == "bind":
                raw_src = str(vol.get("source", ""))
                if "docker.sock" in raw_src:
                    raise SystemExit(f"Service {name} must not mount docker.sock")
                resolved_src = Path(raw_src).resolve()
                if not resolved_src.is_relative_to(monitoring_root):
                    raise SystemExit(f"Service {name} bind source {resolved_src} escapes {monitoring_root}")
                actual_binds.add((resolved_src, str(vol.get("target", "")), bool(vol.get("read_only", False))))
        exp_binds = expected_binds.get(name, set())
        if actual_binds != exp_binds:
            raise SystemExit(f"Service {name} bind mounts {actual_binds} != expected {exp_binds}")

    app_env = svcs["app"].get("environment", {})
    for flag in ("API_AUTH_ENABLED", "NETWORK_POLICY_ENABLED"):
        if str(app_env.get(flag, "")).lower() != "false":
            raise SystemExit(f"{flag} must be false in the isolated Ansible lab")
    for secret in ("API_KEY", "ALLOWED_NETWORKS"):
        if app_env.get(secret, ""):
            raise SystemExit(f"{secret} must be empty in the isolated Ansible lab")

    if str(app_env.get("TELEGRAM_ENABLED", "")).lower() != "false":
        raise SystemExit("TELEGRAM_ENABLED must be false")
    if str(app_env.get("TELEGRAM_BOT_TOKEN", "")) != "" or str(app_env.get("TELEGRAM_CHAT_ID", "")) != "":
        raise SystemExit("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be empty")
    if str(app_env.get("MONITORING_ENABLED", "")).lower() != "false":
        raise SystemExit("MONITORING_ENABLED must be false")

    grafana_grace = svcs["grafana"].get("stop_grace_period")
    if str(grafana_grace) not in ("30s", "30000000000"):
        raise SystemExit(f"Grafana stop_grace_period {grafana_grace!r} != 30s")

    vols = cfg.get("volumes") or {}
    if set(vols.keys()) != EXPECTED_VOLUMES:
        raise SystemExit(f"Effective volumes {sorted(vols)} != {sorted(EXPECTED_VOLUMES)}")
    for vol_name, vol_cfg in vols.items():
        vc = vol_cfg or {}
        if vc.get("external"):
            raise SystemExit(f"Volume {vol_name} must not be external")
        actual_name = vc.get("name", f"{args.project_name}_{vol_name}")
        if actual_name != f"{args.project_name}_{vol_name}":
            raise SystemExit(f"Volume {vol_name} actual name {actual_name!r} != {args.project_name}_{vol_name!r}")
        if vc.get("driver_opts"):
            raise SystemExit(f"Volume {vol_name} must not define driver_opts")

    nets = cfg.get("networks") or {}
    for net_name, net_cfg in nets.items():
        nc = net_cfg or {}
        if nc.get("external"):
            raise SystemExit(f"Network {net_name} must not be external")
        actual_net = nc.get("name", f"{args.project_name}_{net_name}")
        if not actual_net.startswith(f"{args.project_name}_"):
            raise SystemExit(f"Network {net_name} actual name {actual_net!r} does not belong to {args.project_name!r}")
        if nc.get("driver_opts"):
            raise SystemExit(f"Network {net_name} must not define driver_opts")


def main() -> int:
    args = parse_args()
    check_upstream_consistency(Path(args.upstream_compose), Path(args.deploy_root) / "compose.yml")
    check_effective_config(args)
    print("COMPOSE_SAFETY_VALIDATION_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
