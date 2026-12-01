#!/usr/bin/env python3
"""Unit tests for docker_guard.py, safe_destroy.py, and ci_cleanup.py (all destructive ops mocked)."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_cleanup  # noqa: E402
import docker_guard  # noqa: E402
import safe_destroy  # noqa: E402
import validate_plan  # noqa: E402


NET_ID = "a" * 64
LOCAL_LABELS = {
    "managed_by": "terraform",
    "project": "infrapulse-terraform",
    "environment": "local",
    "stage": "16",
}


def cp(rc: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["mock"], returncode=rc, stdout=stdout, stderr=stderr)


def expect_fail(fn) -> None:
    try:
        fn()
    except (SystemExit, docker_guard.DockerGuardError):
        return
    raise AssertionError("Expected failure, but call succeeded")


def test_docker_guard_cases() -> int:
    passed = 0

    # 1. Conflicting DOCKER_HOST rejected
    with mock.patch.dict(os.environ, {"DOCKER_HOST": "tcp://192.0.2.1:2375"}, clear=False):
        expect_fail(docker_guard.sanitized_docker_env)
        passed += 1

    # 2. Docker daemon unavailable fails closed
    with mock.patch.object(docker_guard, "run_docker", side_effect=[cp(0, "default\n"), cp(1, "", "Cannot connect to the Docker daemon")]):
        expect_fail(docker_guard.verify_docker_daemon)
        passed += 1

    # 3. Docker inspection permission error fails closed (not treated as missing)
    with mock.patch.object(docker_guard, "run_docker", return_value=cp(1, "", "permission denied while trying to connect")):
        expect_fail(lambda: docker_guard.inspect_network("infrapulse-terraform_net"))
        passed += 1

    # 4. Malformed inspection JSON fails closed
    with mock.patch.object(docker_guard, "run_docker", return_value=cp(0, "{not-json", "")):
        expect_fail(lambda: docker_guard.inspect_volume("infrapulse-terraform_postgres_data"))
        passed += 1

    # 5. Missing resource returns None cleanly
    with mock.patch.object(docker_guard, "run_docker", return_value=cp(1, "", "Error: No such network: infrapulse-terraform_net")):
        assert docker_guard.inspect_network("infrapulse-terraform_net") is None
        passed += 1

    # 6. Existing resource name collision detected by validate_plan.check_live_collisions
    with mock.patch.object(docker_guard, "verify_docker_daemon", return_value="29.9.3"):
        with mock.patch.object(docker_guard, "inspect_network", return_value={"Id": NET_ID}):
            expect_fail(lambda: validate_plan.check_live_collisions("infrapulse-terraform"))
            passed += 1

    return passed


def base_state_subprocess(net_id: str = NET_ID):
    addrs = "\n".join(sorted(validate_plan.expected_addresses())) + "\n"

    def _side_effect(cmd, **kwargs):
        if cmd[:3] == ["terraform", "state", "list"]:
            return cp(0, addrs)
        if cmd[:4] == ["terraform", "output", "-raw", "environment_identity"]:
            return cp(0, "infrapulse-terraform:local\n")
        if cmd[:4] == ["terraform", "output", "-raw", "network_id"]:
            return cp(0, f"{net_id}\n")
        raise AssertionError(f"Unexpected destructive or unmocked subprocess call: {cmd}")

    return _side_effect


def mock_live_resources(
    net_id: str = NET_ID,
    net_labels: dict | None = None,
    net_containers: dict | None = None,
    vol_driver: str = "local",
    containers: list | None = None,
):
    n_lbl = LOCAL_LABELS if net_labels is None else net_labels
    n_data = {
        "Id": net_id,
        "Driver": "bridge",
        "Labels": n_lbl,
        "Containers": net_containers or {},
    }

    def _vol(name: str):
        return {"Name": name, "Driver": vol_driver, "Labels": dict(LOCAL_LABELS)}

    return (
        mock.patch.object(docker_guard, "verify_docker_daemon", return_value="29.9.3"),
        mock.patch.object(docker_guard, "inspect_network", return_value=n_data),
        mock.patch.object(docker_guard, "inspect_volume", side_effect=_vol),
        mock.patch.object(docker_guard, "inspect_all_containers", return_value=containers or []),
    )


def test_safe_destroy_cases() -> int:
    passed = 0

    # 7. Missing/invalid network ID from state rejected
    with mock.patch.object(safe_destroy.subprocess, "run", side_effect=base_state_subprocess(net_id="bad-id")):
        expect_fail(lambda: safe_destroy.verify_state_and_live_resources(".", "infrapulse-terraform", "local"))
        passed += 1

    # 8. Mismatched live network ID rejected
    p1, p2, p3, p4 = mock_live_resources(net_id="b" * 64)
    with mock.patch.object(safe_destroy.subprocess, "run", side_effect=base_state_subprocess(net_id=NET_ID)), p1, p2, p3, p4:
        expect_fail(lambda: safe_destroy.verify_state_and_live_resources(".", "infrapulse-terraform", "local"))
        passed += 1

    # 9. Incorrect live ownership labels rejected
    p1, p2, p3, p4 = mock_live_resources(net_labels={"managed_by": "manual"})
    with mock.patch.object(safe_destroy.subprocess, "run", side_effect=base_state_subprocess()), p1, p2, p3, p4:
        expect_fail(lambda: safe_destroy.verify_state_and_live_resources(".", "infrapulse-terraform", "local"))
        passed += 1

    # 10. Unexpected volume driver rejected
    p1, p2, p3, p4 = mock_live_resources(vol_driver="nfs")
    with mock.patch.object(safe_destroy.subprocess, "run", side_effect=base_state_subprocess()), p1, p2, p3, p4:
        expect_fail(lambda: safe_destroy.verify_state_and_live_resources(".", "infrapulse-terraform", "local"))
        passed += 1

    # 11. Attached network rejected
    p1, p2, p3, p4 = mock_live_resources(net_containers={"cid123": {"Name": "rogue"}})
    with mock.patch.object(safe_destroy.subprocess, "run", side_effect=base_state_subprocess()), p1, p2, p3, p4:
        expect_fail(lambda: safe_destroy.verify_state_and_live_resources(".", "infrapulse-terraform", "local"))
        passed += 1

    # 12. Running or stopped container volume reference rejected
    for state_name in ("running", "exited"):
        cont = [{"Name": f"/test-{state_name}", "State": {"Status": state_name}, "NetworkSettings": {"Networks": {}}, "Mounts": [{"Type": "volume", "Name": "infrapulse-terraform_postgres_data"}]}]
        p1, p2, p3, p4 = mock_live_resources(containers=cont)
        with mock.patch.object(safe_destroy.subprocess, "run", side_effect=base_state_subprocess()), p1, p2, p3, p4:
            expect_fail(lambda: safe_destroy.verify_state_and_live_resources(".", "infrapulse-terraform", "local"))
            passed += 1

    # 13. Missing explicit local destroy approval (--confirm-volume-destroy) rejected without running terraform apply
    with mock.patch.object(safe_destroy.subprocess, "run") as m_sub:
        with mock.patch.object(sys, "argv", ["safe_destroy.py", "--workdir", ".", "--project-name", "infrapulse-terraform", "--environment", "local", "--destroy-plan", "d.tfplan", "--validator-script", "v.py", "--use-existing-plan", "--expected-sha256", "a" * 64, "--apply"]):
            expect_fail(safe_destroy.main)
            assert m_sub.call_count == 0
            passed += 1

    # 14. Missing --expected-sha256 on local --apply rejected without running terraform apply
    with mock.patch.object(safe_destroy.subprocess, "run") as m_sub:
        with mock.patch.object(sys, "argv", ["safe_destroy.py", "--workdir", ".", "--project-name", "infrapulse-terraform", "--environment", "local", "--destroy-plan", "d.tfplan", "--validator-script", "v.py", "--confirm-volume-destroy", "--apply"]):
            expect_fail(safe_destroy.main)
            assert m_sub.call_count == 0
            passed += 1

    # 15. Incorrect plan checksum rejected
    with tempfile.TemporaryDirectory() as td:
        plan_file = Path(td) / "destroy.tfplan"
        plan_file.write_bytes(b"plan-bytes")
        expect_fail(lambda: safe_destroy.check_plan_checksum(plan_file, "0" * 64))
        passed += 1

    return passed


def test_ci_cleanup_cases() -> int:
    passed = 0
    # 16. Unowned CI resource (wrong ci_run_id) is NEVER deleted
    unowned_net = {"Labels": {"managed_by": "terraform", "project": "infrapulse-terraform-ci", "environment": "ci", "stage": "16", "ci_run_id": "99999"}}
    with mock.patch.object(docker_guard, "verify_docker_daemon", return_value="29.9.3"):
        with mock.patch.object(docker_guard, "inspect_all_containers", return_value=[]):
            with mock.patch.object(docker_guard, "inspect_network", return_value=unowned_net):
                with mock.patch.object(docker_guard, "inspect_volume", return_value=None):
                    with mock.patch.object(docker_guard, "run_docker") as m_rm:
                        with mock.patch.object(sys, "argv", ["ci_cleanup.py", "--ci-run-id", "12345"]):
                            assert ci_cleanup.main() == 0
                            assert m_rm.call_count == 0
                            passed += 1
    return passed


def main() -> int:
    g = test_docker_guard_cases()
    s = test_safe_destroy_cases()
    c = test_ci_cleanup_cases()
    print(f"TERRAFORM_SAFETY_TESTS_OK: docker_guard={g} safe_destroy={s} ci_cleanup={c} total={g + s + c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
