#!/usr/bin/env python3
"""Fail-closed Kubernetes, Kind, and Docker safety guards for Stage 17."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ALLOWED_LOCAL_CLUSTER = "infrapulse-kind"
CI_CLUSTER_PATTERN = re.compile(r"^infrapulse-ci-[0-9]+-[0-9]+$")
ALLOWED_DOCKER_CONTEXTS = {"default"}
ALLOWED_DOCKER_HOST_PREFIXES = ("unix:///var/run/docker.sock",)


class GuardError(RuntimeError):
    """Raised fail-closed when any Kubernetes or Docker safety invariant fails."""


@dataclass(frozen=True)
class DockerInventory:
    containers: tuple[str, ...]
    networks: tuple[str, ...]
    volumes: tuple[str, ...]


def validate_cluster_name(cluster_name: str, allow_ci: bool = False) -> str:
    if cluster_name == ALLOWED_LOCAL_CLUSTER:
        return cluster_name
    if allow_ci and CI_CLUSTER_PATTERN.match(cluster_name):
        return cluster_name
    raise GuardError(
        f"Refusing unapproved cluster name '{cluster_name}'. "
        f"Expected '{ALLOWED_LOCAL_CLUSTER}' or CI pattern."
    )


def verify_docker_endpoint(
    runner=subprocess.run,
    env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Fail-closed verification that Docker points to the expected local daemon."""
    active_env = os.environ if env is None else env
    docker_host = active_env.get("DOCKER_HOST", "")
    if active_env.get("DOCKER_CONTEXT", "") not in ("", "default"):
        raise GuardError("Unexpected DOCKER_CONTEXT override.")
    if docker_host and docker_host not in ALLOWED_DOCKER_HOST_PREFIXES:
        raise GuardError(
            f"Refusing non-local DOCKER_HOST '{docker_host}'. "
            f"Allowed prefixes: {ALLOWED_DOCKER_HOST_PREFIXES}"
        )

    proc = runner(
        ["docker", "context", "inspect", "--format", "{{json .}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise GuardError(f"Failed to inspect Docker context: {proc.stderr.strip()}")

    try:
        payload = json.loads(proc.stdout)
        ctx = payload[0] if isinstance(payload, list) else payload
        name = ctx.get("Name", "")
        endpoint = ctx.get("Endpoints", {}).get("docker", {}).get("Host", "")
    except (json.JSONDecodeError, IndexError, AttributeError, TypeError) as exc:
        raise GuardError(f"Malformed Docker context JSON: {exc}") from exc

    if name not in ALLOWED_DOCKER_CONTEXTS:
        raise GuardError(
            f"Refusing Docker context '{name}'. Expected one of {sorted(ALLOWED_DOCKER_CONTEXTS)}."
        )
    if endpoint not in ALLOWED_DOCKER_HOST_PREFIXES:
        raise GuardError(f"Refusing Docker endpoint '{endpoint}'.")

    return {"context": name, "endpoint": endpoint}


def snapshot_docker_inventory(runner=subprocess.run, exclude_node: str = "", exclude_volumes: tuple[str, ...] = ()) -> DockerInventory:
    """Capture unrelated resource identities; exclude only explicitly identified node resources."""
    def _lines(cmd):
        proc = runner(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise GuardError(f"Docker inventory failed: {proc.stderr.strip()}")
        return tuple(sorted(line.strip() for line in proc.stdout.splitlines() if line.strip()))

    containers = tuple(c for c in _lines(["docker", "ps", "-a", "--no-trunc", "--format", "{{.ID}} {{.Names}}"])
                       if not exclude_node or c.split()[-1] != exclude_node)
    networks = tuple(n for n in _lines(["docker", "network", "ls", "--no-trunc", "--format", "{{.ID}} {{.Name}}"])
                     if n.split()[-1] != "kind")
    volumes = tuple(v for v in _lines(["docker", "volume", "ls", "--format", "{{.Name}}"])
                    if v not in exclude_volumes)
    return DockerInventory(containers=containers, networks=networks, volumes=volumes)


def assert_docker_inventory_preserved(baseline: DockerInventory, runner=subprocess.run,
                                      exclude_node: str = "", exclude_volumes: tuple[str, ...] = ()) -> None:
    current = snapshot_docker_inventory(runner, exclude_node, exclude_volumes)
    if current != baseline:
        raise GuardError(f"Unrelated Docker resources changed: baseline={baseline}, current={current}")


def check_no_cluster_collision(
    cluster_name: str,
    allow_ci: bool = False,
    runner=subprocess.run,
) -> None:
    validate_cluster_name(cluster_name, allow_ci=allow_ci)
    proc = runner(["kind", "get", "clusters"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise GuardError(f"Failed to list Kind clusters: {proc.stderr.strip()}")
    existing = {line.strip() for line in proc.stdout.splitlines() if line.strip()}
    if cluster_name in existing:
        raise GuardError(
            f"Kind cluster '{cluster_name}' already exists; refusing to adopt or overwrite."
        )


def verify_kubeconfig_and_context(
    kubeconfig_path: str | Path,
    expected_cluster: str,
    expected_kubeconfig_dir: str | Path | None = None,
    allow_ci: bool = False,
    runner=subprocess.run,
    check_permissions: bool = True,
) -> dict[str, str]:
    """Verify kubeconfig isolation, file mode 0600, context name, and 127.0.0.1 endpoint."""
    validate_cluster_name(expected_cluster, allow_ci=allow_ci)
    kc = Path(kubeconfig_path).expanduser().resolve()
    if not kc.is_file():
        raise GuardError(f"Dedicated kubeconfig does not exist: {kc}")

    if expected_kubeconfig_dir is not None:
        exp_dir = Path(expected_kubeconfig_dir).expanduser().resolve()
        if kc.parent != exp_dir:
            raise GuardError(f"Kubeconfig '{kc}' is outside expected directory '{exp_dir}'.")

    if check_permissions and os.name != "nt":
        mode = stat.S_IMODE(kc.stat().st_mode)
        if mode & 0o077 != 0:
            raise GuardError(
                f"Kubeconfig '{kc}' has overly permissive mode {oct(mode)}; expected 0600."
            )

    expected_context = f"kind-{expected_cluster}"
    proc = runner(
        ["kubectl", "--kubeconfig", str(kc), "config", "view", "--raw=false", "-o", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise GuardError(f"Failed to inspect kubeconfig via kubectl: {proc.stderr.strip()}")

    try:
        cfg = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise GuardError(f"Malformed kubeconfig JSON: {exc}") from exc

    current_ctx = cfg.get("current-context", "")
    if current_ctx != expected_context:
        raise GuardError(
            f"Unexpected current-context '{current_ctx}'; expected '{expected_context}'."
        )

    contexts = {c.get("name"): c.get("context", {}) for c in cfg.get("contexts", [])}
    if expected_context not in contexts:
        raise GuardError(f"Context '{expected_context}' missing in kubeconfig '{kc}'.")

    cluster_ref = contexts[expected_context].get("cluster", "")
    if cluster_ref != expected_context:
        raise GuardError(
            f"Context '{expected_context}' points to cluster '{cluster_ref}', expected '{expected_context}'."
        )

    clusters = {c.get("name"): c.get("cluster", {}) for c in cfg.get("clusters", [])}
    server_url = clusters.get(cluster_ref, {}).get("server", "")
    parsed = urlparse(server_url)
    if parsed.scheme != "https" or parsed.hostname != "127.0.0.1":
        raise GuardError(
            f"Refusing non-loopback or insecure Kubernetes API endpoint '{server_url}'. "
            "Expected https://127.0.0.1:<port>."
        )

    return {
        "kubeconfig": str(kc),
        "context": current_ctx,
        "server": server_url,
    }


def verify_kind_node_container(
    cluster_name: str,
    allow_ci: bool = False,
    runner=subprocess.run,
) -> str:
    """Verify the local Kind control-plane container exists with expected Kind ownership label."""
    validate_cluster_name(cluster_name, allow_ci=allow_ci)
    node_name = f"{cluster_name}-control-plane"
    proc = runner(
        ["docker", "inspect", "--format", "{{json .Config.Labels}}", node_name],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise GuardError(f"Kind node container '{node_name}' not found: {proc.stderr.strip()}")

    try:
        labels = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise GuardError(f"Malformed container labels JSON for '{node_name}': {exc}") from exc

    if labels.get("io.x-k8s.kind.cluster") != cluster_name:
        raise GuardError(
            f"Container '{node_name}' label io.x-k8s.kind.cluster="
            f"'{labels.get('io.x-k8s.kind.cluster')}' != '{cluster_name}'."
        )
    return node_name


def validate_rendered_manifests(docs: list[dict[str, Any]]) -> list[str]:
    """Validate rendered Kubernetes manifests for restricted PSS, probes, limits, and safe Services."""
    errors: list[str] = []
    if not docs:
        return ["No rendered Kubernetes documents found."]

    for doc in docs:
        if not isinstance(doc, dict):
            continue
        kind = doc.get("kind", "")
        name = doc.get("metadata", {}).get("name", "<unnamed>")

        if kind == "Service":
            svc_type = doc.get("spec", {}).get("type", "ClusterIP")
            if svc_type in {"NodePort", "LoadBalancer"}:
                errors.append(f"Service/{name}: forbidden type '{svc_type}'.")

        if kind in {"Deployment", "StatefulSet", "Job"}:
            pod_spec = (
                doc.get("spec", {}).get("template", {}).get("spec", {})
            )
            if pod_spec.get("automountServiceAccountToken") is not False:
                errors.append(f"{kind}/{name}: automountServiceAccountToken must be false.")
            if pod_spec.get("hostNetwork") or pod_spec.get("hostPID") or pod_spec.get("hostIPC"):
                errors.append(f"{kind}/{name}: host namespaces are forbidden.")

            pod_sc = pod_spec.get("securityContext", {})
            if pod_sc.get("runAsNonRoot") is not True:
                errors.append(f"{kind}/{name}: pod securityContext.runAsNonRoot must be true.")
            if pod_sc.get("seccompProfile", {}).get("type") != "RuntimeDefault":
                errors.append(f"{kind}/{name}: seccompProfile.type must be RuntimeDefault.")

            for c in pod_spec.get("containers", []):
                cname = c.get("name", "<unnamed>")
                image = c.get("image", "")
                if image.endswith(":latest") or ("@" not in image and ":" not in image):
                    errors.append(f"{kind}/{name} container {cname}: unpinned image '{image}'.")
                if "@" in image:
                    digest_part = image.split("@", 1)[1]
                    if not re.match(r"^sha256:[0-9a-f]{64}$", digest_part):
                        errors.append(
                            f"{kind}/{name} container {cname}: invalid sha256 digest length/format '{digest_part}'."
                        )
                sc = c.get("securityContext", {})
                if sc.get("allowPrivilegeEscalation") is not False:
                    errors.append(
                        f"{kind}/{name} container {cname}: allowPrivilegeEscalation must be false."
                    )
                if sc.get("capabilities", {}).get("drop") != ["ALL"]:
                    errors.append(
                        f"{kind}/{name} container {cname}: capabilities.drop must be ['ALL']."
                    )
                res = c.get("resources", {})
                if not res.get("requests") or not res.get("limits"):
                    errors.append(
                        f"{kind}/{name} container {cname}: explicit resources requests and limits required."
                    )

    return errors
