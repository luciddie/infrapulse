#!/usr/bin/env python3
"""Unit tests for Stage 17 Kubernetes safety guards, destroy boundaries, and Helm manifests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from k8s_guard import (  # noqa: E402
    GuardError,
    check_no_cluster_collision,
    validate_cluster_name,
    validate_rendered_manifests,
    verify_docker_endpoint,
    verify_kind_node_container,
    verify_kubeconfig_and_context,
)
from safe_cluster_destroy import destroy_cluster  # noqa: E402


class _FakeProc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class TestK8sSafetyGuards(unittest.TestCase):
    def test_rejects_unknown_cluster_identity(self):
        with self.assertRaises(GuardError):
            validate_cluster_name("production-cluster", allow_ci=False)
        with self.assertRaises(GuardError):
            validate_cluster_name("infrapulse-ci-123-1", allow_ci=False)
        self.assertEqual(
            validate_cluster_name("infrapulse-ci-123-1", allow_ci=True),
            "infrapulse-ci-123-1",
        )

    def test_rejects_wrong_docker_daemon_endpoint(self):
        with self.assertRaises(GuardError):
            verify_docker_endpoint(env={"DOCKER_HOST": "tcp://10.0.0.5:2376"})

        def fake_remote_ctx(cmd, **_kwargs):
            return _FakeProc(
                stdout=json.dumps([
                    {"Name": "remote-prod", "Endpoints": {"docker": {"Host": "ssh://prod"}}}
                ])
            )

        with self.assertRaises(GuardError):
            verify_docker_endpoint(runner=fake_remote_ctx, env={})

    def test_rejects_docker_socket_suffix_and_context_override(self):
        for env in (
            {"DOCKER_HOST": "unix:///var/run/docker.sock.other"},
            {"DOCKER_CONTEXT": "remote"},
        ):
            with self.assertRaises(GuardError):
                verify_docker_endpoint(env=env)

    def test_inventory_excludes_only_approved_node_and_volume(self):
        from k8s_guard import snapshot_docker_inventory
        def fake(cmd, **kwargs):
            if cmd[1] == "ps":
                return _FakeProc(stdout="id1 infrapulse-kind-control-plane\nid2 infrapulse-kind-other\nid3 infrapulse-db\n")
            if cmd[1] == "network":
                return _FakeProc(stdout="net1 kind\nnet2 dev\n")
            return _FakeProc(stdout="node-volume\ndev-volume\n")
        result = snapshot_docker_inventory(fake, "infrapulse-kind-control-plane", ("node-volume",))
        self.assertEqual(result.containers, ("id2 infrapulse-kind-other", "id3 infrapulse-db"))
        self.assertEqual(result.networks, ("net2 dev",))
        self.assertEqual(result.volumes, ("dev-volume",))

    def test_rejects_existing_cluster_collision(self):
        def fake_kind_clusters(cmd, **_kwargs):
            return _FakeProc(stdout="other-cluster\ninfrapulse-kind\n")

        with self.assertRaises(GuardError):
            check_no_cluster_collision("infrapulse-kind", runner=fake_kind_clusters)

    def test_rejects_remote_context_and_non_loopback_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            kc = Path(tmp) / "infrapulse-kind.config"
            kc.write_text("dummy", encoding="utf-8")
            if os.name != "nt":
                os.chmod(kc, 0o600)

            def fake_remote_ctx(cmd, **_kwargs):
                return _FakeProc(
                    stdout=json.dumps({
                        "current-context": "prod-admin",
                        "contexts": [{"name": "prod-admin", "context": {"cluster": "prod"}}],
                        "clusters": [{"name": "prod", "cluster": {"server": "https://10.0.0.10:6443"}}],
                    })
                )

            with self.assertRaises(GuardError):
                verify_kubeconfig_and_context(
                    kc, "infrapulse-kind", runner=fake_remote_ctx, check_permissions=False
                )

            def fake_bad_endpoint(cmd, **_kwargs):
                return _FakeProc(
                    stdout=json.dumps({
                        "current-context": "kind-infrapulse-kind",
                        "contexts": [
                            {"name": "kind-infrapulse-kind", "context": {"cluster": "kind-infrapulse-kind"}}
                        ],
                        "clusters": [
                            {
                                "name": "kind-infrapulse-kind",
                                "cluster": {"server": "https://192.168.1.50:6443"},
                            }
                        ],
                    })
                )

            with self.assertRaises(GuardError):
                verify_kubeconfig_and_context(
                    kc, "infrapulse-kind", runner=fake_bad_endpoint, check_permissions=False
                )

    def test_rejects_unapproved_destructive_operation(self):
        with self.assertRaises(GuardError):
            destroy_cluster(
                cluster_name="infrapulse-kind",
                kubeconfig_path="/tmp/nonexistent",
                confirm_cluster_destroy="wrong-name",
            )

    def test_destroy_requires_exact_node_id_before_docker_calls(self):
        def no_calls(*args, **kwargs):
            self.fail("Docker must not be accessed without approved node ID")
        with self.assertRaises(GuardError):
            destroy_cluster("infrapulse-kind", "/tmp/nonexistent", "infrapulse-kind", runner=no_calls)

    def test_verifies_kind_node_label_fail_closed(self):
        def fake_wrong_label(cmd, **_kwargs):
            return _FakeProc(stdout=json.dumps({"io.x-k8s.kind.cluster": "other-cluster"}))

        with self.assertRaises(GuardError):
            verify_kind_node_container("infrapulse-kind", runner=fake_wrong_label)

    def test_manifest_security_validator_rejects_nodeport_and_privileged(self):
        bad_docs = [
            {"kind": "Service", "metadata": {"name": "bad-svc"}, "spec": {"type": "NodePort"}},
            {
                "kind": "Deployment",
                "metadata": {"name": "bad-app"},
                "spec": {
                    "template": {
                        "spec": {
                            "automountServiceAccountToken": True,
                            "containers": [
                                {"name": "app", "image": "infrapulse:latest"}
                            ],
                        }
                    }
                },
            },
        ]
        errs = validate_rendered_manifests(bad_docs)
        self.assertTrue(any("NodePort" in e for e in errs))
        self.assertTrue(any("automountServiceAccountToken" in e for e in errs))
        self.assertTrue(any("unpinned image" in e for e in errs))

    def test_manifest_validator_rejects_malformed_sha256_digest(self):
        bad_docs = [
            {
                "kind": "Deployment",
                "metadata": {"name": "bad-digest"},
                "spec": {
                    "template": {
                        "spec": {
                            "automountServiceAccountToken": False,
                            "securityContext": {
                                "runAsNonRoot": True,
                                "seccompProfile": {"type": "RuntimeDefault"},
                            },
                            "containers": [
                                {
                                    "name": "app",
                                    "image": "ghcr.io/luciddie/infrapulse@sha256:abc123",
                                    "securityContext": {
                                        "allowPrivilegeEscalation": False,
                                        "capabilities": {"drop": ["ALL"]},
                                    },
                                    "resources": {
                                        "requests": {"cpu": "100m", "memory": "128Mi"},
                                        "limits": {"cpu": "500m", "memory": "256Mi"},
                                    },
                                }
                            ],
                        }
                    }
                },
            }
        ]
        errs = validate_rendered_manifests(bad_docs)
        self.assertTrue(any("invalid sha256 digest" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
