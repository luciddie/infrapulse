#!/usr/bin/env python3
"""Fail-closed Docker CLI helper enforcing unix:///var/run/docker.sock."""

import json
import os
import subprocess
from typing import Any


EXPECTED_DOCKER_HOST = "unix:///var/run/docker.sock"


class DockerGuardError(RuntimeError):
    """Raised when Docker daemon connectivity, context, or JSON output fails."""


def sanitized_docker_env() -> dict[str, str]:
    caller_host = os.environ.get("DOCKER_HOST", "")
    if caller_host and caller_host != EXPECTED_DOCKER_HOST:
        raise DockerGuardError(
            f"Conflicting DOCKER_HOST={caller_host!r}; expected {EXPECTED_DOCKER_HOST!r}."
        )
    caller_ctx = os.environ.get("DOCKER_CONTEXT", "")
    if caller_ctx and caller_ctx != "default":
        raise DockerGuardError(
            f"Conflicting DOCKER_CONTEXT={caller_ctx!r}; expected 'default'."
        )

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "DOCKER_API_VERSION"}
    }
    env["DOCKER_HOST"] = EXPECTED_DOCKER_HOST
    return env


def run_docker(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    run_env = env if env is not None else sanitized_docker_env()
    return subprocess.run(
        ["docker", *args],
        env=run_env,
        capture_output=True,
        text=True,
        check=False,
    )


def verify_docker_daemon() -> str:
    env = sanitized_docker_env()
    ctx = run_docker(["context", "show"], env=env)
    if ctx.returncode != 0 or ctx.stdout.strip() != "default":
        raise DockerGuardError(f"Unexpected Docker context {ctx.stdout.strip()!r}; {ctx.stderr.strip()}")

    info = run_docker(["info", "--format", "{{.ServerVersion}}"], env=env)
    if info.returncode != 0 or not info.stdout.strip():
        raise DockerGuardError(f"Docker daemon unreachable on {EXPECTED_DOCKER_HOST}: {info.stderr.strip()}")
    return info.stdout.strip()


def _parse_single_inspect(res: subprocess.CompletedProcess[str], kind: str, name: str) -> dict[str, Any] | None:
    if res.returncode != 0:
        err = res.stderr.strip().lower()
        if f"no such {kind}" in err or f"{kind} {name.lower()} not found" in err:
            return None
        raise DockerGuardError(f"docker {kind} inspect {name!r} failed (rc={res.returncode}): {res.stderr.strip()}")
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise DockerGuardError(f"Malformed JSON from docker {kind} inspect {name!r}: {exc}") from exc
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        raise DockerGuardError(f"Unexpected JSON structure from docker {kind} inspect {name!r}")
    return data[0]


def inspect_network(name: str) -> dict[str, Any] | None:
    res = run_docker(["network", "inspect", name])
    return _parse_single_inspect(res, "network", name)


def inspect_volume(name: str) -> dict[str, Any] | None:
    res = run_docker(["volume", "inspect", name])
    return _parse_single_inspect(res, "volume", name)


def inspect_all_containers() -> list[dict[str, Any]]:
    cids_res = run_docker(["ps", "-a", "-q"])
    if cids_res.returncode != 0:
        raise DockerGuardError(f"docker ps -a -q failed: {cids_res.stderr.strip()}")
    cids = [line.strip() for line in cids_res.stdout.splitlines() if line.strip()]
    if not cids:
        return []
    insp_res = run_docker(["inspect", *cids])
    if insp_res.returncode != 0:
        raise DockerGuardError(f"docker inspect containers failed: {insp_res.stderr.strip()}")
    try:
        data = json.loads(insp_res.stdout)
    except json.JSONDecodeError as exc:
        raise DockerGuardError(f"Malformed JSON from docker inspect containers: {exc}") from exc
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise DockerGuardError("Unexpected JSON structure from docker inspect containers")
    return data
