#!/usr/bin/env python3
"""Deterministic regression tests for validate_compose.py and publish_config.py."""

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = REPO_ROOT / "ansible" / "tests" / "validate_compose.py"
PUBLISHER = REPO_ROOT / "ansible" / "roles" / "infrapulse" / "files" / "publish_config.py"
UPSTREAM_COMPOSE = REPO_ROOT / "compose.yml"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_valid_stage(stage: Path) -> None:
    (stage / "scripts" / "deploy").mkdir(parents=True, exist_ok=True)
    for name in ("lib.sh", "deploy.sh", "rollback.sh"):
        shutil.copyfile(REPO_ROOT / "scripts" / "deploy" / name, stage / "scripts" / "deploy" / name)
        os.chmod(stage / "scripts" / "deploy" / name, 0o755)

    shutil.copyfile(REPO_ROOT / "compose.deploy.yml", stage / "compose.deploy.yml")
    os.chmod(stage / "compose.deploy.yml", 0o644)
    shutil.copytree(REPO_ROOT / "monitoring", stage / "monitoring")

    (stage / ".env").write_text(
        "POSTGRES_PASSWORD=test_password_12345\n"
        "GF_SECURITY_ADMIN_PASSWORD=test_grafana_pass_12345\n"
        "DB_HOST=postgres\nDB_PORT=5432\nDB_NAME=infrapulse\nDB_USER=infrapulse\n"
        "MONITORING_ENABLED=false\nMONITORING_INTERVAL=60\nMONITORING_WORKERS=4\n"
        "INCIDENT_FAILURE_THRESHOLD=3\nSERVICE_INCIDENT_FAILURE_THRESHOLD=3\n"
        "TELEGRAM_ENABLED=false\nTELEGRAM_BOT_TOKEN=\nTELEGRAM_CHAT_ID=\n",
        encoding="utf-8",
    )
    os.chmod(stage / ".env", 0o600)

    up = yaml.safe_load(UPSTREAM_COMPOSE.read_text(encoding="utf-8"))
    ports_map = {
        "postgres": "127.0.0.1:25432:5432",
        "app": "127.0.0.1:28000:8000",
        "prometheus": "127.0.0.1:29090:9090",
        "grafana": "127.0.0.1:23000:3000",
        "alertmanager": "127.0.0.1:29093:9093",
    }
    mem_map = {
        "postgres": "256m",
        "app": "256m",
        "prometheus": "256m",
        "grafana": "384m",
        "alertmanager": "128m",
    }
    for name, svc in up["services"].items():
        svc.pop("container_name", None)
        if name in ports_map:
            svc["ports"] = [ports_map[name]]
        if name in mem_map:
            svc["mem_limit"] = mem_map[name]
        if name == "grafana":
            svc["stop_grace_period"] = "30s"
    (stage / "compose.yml").write_text(yaml.safe_dump(up, sort_keys=False), encoding="utf-8")
    os.chmod(stage / "compose.yml", 0o644)


def run_validator(stage: Path, digest: str = "sha256:" + ("0" * 64)) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(VALIDATOR),
            "--upstream-compose",
            str(UPSTREAM_COMPOSE),
            "--deploy-root",
            str(stage),
            "--project-name",
            "infrapulse-ansible",
            "--digest",
            digest,
            "--port-app",
            "28000",
            "--port-postgres",
            "25432",
            "--port-prometheus",
            "29090",
            "--port-grafana",
            "23000",
            "--port-alertmanager",
            "29093",
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def run_publisher(stage: Path, deploy_root: Path, extra_args: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(PUBLISHER),
        "--staging-dir",
        str(stage),
        "--deploy-root",
        str(deploy_root),
        "--upstream-compose",
        str(UPSTREAM_COMPOSE),
        "--validator-script",
        str(VALIDATOR),
        "--project-name",
        "infrapulse-ansible",
        "--port-app",
        "28000",
        "--port-postgres",
        "25432",
        "--port-prometheus",
        "29090",
        "--port-grafana",
        "23000",
        "--port-alertmanager",
        "29093",
    ]
    if extra_args:
        cmd.extend(extra_args)
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def test_validator_cases() -> int:
    passed = 0
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "stage"
        build_valid_stage(stage)

        # 1. Positive baseline
        res = run_validator(stage)
        assert res.returncode == 0 and "COMPOSE_SAFETY_VALIDATION_OK" in res.stdout, res.stderr
        passed += 1

        # 2. Invalid digest
        res = run_validator(stage, digest="latest")
        assert res.returncode != 0
        passed += 1

        # 3. container_name rejected
        cfg = yaml.safe_load((stage / "compose.yml").read_text(encoding="utf-8"))
        cfg["services"]["app"]["container_name"] = "infrapulse-app"
        (stage / "compose.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        assert run_validator(stage).returncode != 0
        passed += 1
        build_valid_stage(stage := Path(tmp) / "stage2")

        # 4. External volume rejected
        cfg = yaml.safe_load((stage / "compose.yml").read_text(encoding="utf-8"))
        cfg["volumes"]["postgres_data"] = {"external": True, "name": "infrapulse_postgres_data"}
        (stage / "compose.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        assert run_validator(stage).returncode != 0
        passed += 1
        build_valid_stage(stage := Path(tmp) / "stage3")

        # 5. Bind mount escaping monitoring/ rejected
        cfg = yaml.safe_load((stage / "compose.yml").read_text(encoding="utf-8"))
        cfg["services"]["app"]["volumes"] = ["/var/run/docker.sock:/var/run/docker.sock:ro"]
        (stage / "compose.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        assert run_validator(stage).returncode != 0
        passed += 1
        build_valid_stage(stage := Path(tmp) / "stage4")

        # 6. Non-loopback port rejected
        cfg = yaml.safe_load((stage / "compose.yml").read_text(encoding="utf-8"))
        cfg["services"]["app"]["ports"] = ["0.0.0.0:28000:8000"]
        (stage / "compose.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        assert run_validator(stage).returncode != 0
        passed += 1
        build_valid_stage(stage := Path(tmp) / "stage5")

        # 7. Privileged or host network rejected
        cfg = yaml.safe_load((stage / "compose.yml").read_text(encoding="utf-8"))
        cfg["services"]["app"]["privileged"] = True
        (stage / "compose.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        assert run_validator(stage).returncode != 0
        passed += 1
        build_valid_stage(stage := Path(tmp) / "stage6")

        # 8. Telegram enabled rejected
        env_txt = (stage / ".env").read_text(encoding="utf-8").replace("TELEGRAM_ENABLED=false", "TELEGRAM_ENABLED=true")
        (stage / ".env").write_text(env_txt, encoding="utf-8")
        assert run_validator(stage).returncode != 0
        passed += 1
        build_valid_stage(stage := Path(tmp) / "stage7")

        # 9. Monitoring enabled rejected
        env_txt = (stage / ".env").read_text(encoding="utf-8").replace("MONITORING_ENABLED=false", "MONITORING_ENABLED=true")
        (stage / ".env").write_text(env_txt, encoding="utf-8")
        assert run_validator(stage).returncode != 0
        passed += 1

    return passed


def test_locking_and_publisher() -> int:
    passed = 0
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "stage"
        deploy_root = Path(tmp) / "deploy"
        deploy_root.mkdir(mode=0o750)
        build_valid_stage(stage)

        # 1. Initial publish succeeds with changed=true
        res1 = run_publisher(stage, deploy_root)
        assert res1.returncode == 0, res1.stderr
        out1 = json.loads(res1.stdout)
        assert out1["changed"] is True
        passed += 1

        # 2. Second identical publish reports changed=false
        res2 = run_publisher(stage, deploy_root)
        assert res2.returncode == 0, res2.stderr
        out2 = json.loads(res2.stdout)
        assert out2["changed"] is False
        passed += 1

        # 3. Lock contention: hold deploy.lock and attempt staged modification
        orig_sha = sha256_file(deploy_root / "compose.deploy.yml")
        (stage / "compose.deploy.yml").write_text(
            (stage / "compose.deploy.yml").read_text(encoding="utf-8") + "\n# lock-test\n",
            encoding="utf-8",
        )
        lock_path = deploy_root / "locks" / "deploy.lock"
        with open(lock_path, "a+", encoding="utf-8") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                res_locked = run_publisher(stage, deploy_root)
                assert res_locked.returncode != 0
                assert "holds lock" in res_locked.stderr
                assert sha256_file(deploy_root / "compose.deploy.yml") == orig_sha
                passed += 1
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

        # 4. Password rotation guard on initialized environment
        (deploy_root / "state").mkdir(exist_ok=True)
        (deploy_root / "state" / "release.json").write_text("{}", encoding="utf-8")
        (stage / ".env").write_text(
            (stage / ".env").read_text(encoding="utf-8").replace("test_password_12345", "rotated_password_999"),
            encoding="utf-8",
        )
        orig_env_sha = sha256_file(deploy_root / ".env")
        res_rot = run_publisher(stage, deploy_root)
        assert res_rot.returncode != 0
        assert sha256_file(deploy_root / ".env") == orig_env_sha
        passed += 1
        (stage / ".env").write_text(
            (stage / ".env").read_text(encoding="utf-8").replace("rotated_password_999", "test_password_12345"),
            encoding="utf-8",
        )

        # 5. Symlink rejection
        (deploy_root / "compose.deploy.yml").unlink()
        (deploy_root / "compose.deploy.yml").symlink_to("/etc/hosts")
        res_sym = run_publisher(stage, deploy_root)
        assert res_sym.returncode != 0
        passed += 1
        (deploy_root / "compose.deploy.yml").unlink()
        assert run_publisher(stage, deploy_root).returncode == 0

        # 6. Stale monitoring file pruning
        stale_file = deploy_root / "monitoring" / "prometheus" / "stale_alerts.yml"
        stale_dir = deploy_root / "monitoring" / "stale_dir"
        stale_file.write_text("stale: true\n", encoding="utf-8")
        stale_dir.mkdir()
        res_prune_fail = run_publisher(stage, deploy_root, ["--inject-fail-before-prune"])
        assert res_prune_fail.returncode != 0
        assert (deploy_root / "state" / "config_publication.pending").exists()
        assert stale_file.exists() and stale_dir.exists()
        res_prune = run_publisher(stage, deploy_root)
        assert res_prune.returncode == 0, res_prune.stderr
        out_prune = json.loads(res_prune.stdout)
        assert out_prune["changed"] is True
        assert "removed:monitoring/prometheus/stale_alerts.yml" in out_prune["changed_files"]
        assert not stale_file.exists() and not stale_dir.exists()
        assert not (deploy_root / "state" / "config_publication.pending").exists()
        passed += 1

        # 7. Interrupted publication leaves pending marker, blocks deploy/rollback, and recovers
        interrupted_root = Path(tmp) / "deploy_interrupted"
        interrupted_root.mkdir(mode=0o750)
        res_fail = run_publisher(stage, interrupted_root, ["--inject-fail-after-first"])
        assert res_fail.returncode != 0
        pending = interrupted_root / "state" / "config_publication.pending"
        assert pending.exists() and (pending.stat().st_mode & 0o777) == 0o600
        lib_check = subprocess.run(
            [
                "bash",
                "-c",
                f'DEPLOY_ROOT="{interrupted_root}" source "{REPO_ROOT / "scripts" / "deploy" / "lib.sh"}" && acquire_deploy_lock',
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert lib_check.returncode != 0 and "config_publication.pending" in lib_check.stderr
        res_rec = run_publisher(stage, interrupted_root)
        assert res_rec.returncode == 0, res_rec.stderr
        assert not pending.exists()
        passed += 1

        # 8. Non-regular destination file rejected
        (deploy_root / "compose.deploy.yml").unlink()
        (deploy_root / "compose.deploy.yml").mkdir()
        res_dir = run_publisher(stage, deploy_root)
        assert res_dir.returncode != 0 and "non-regular" in res_dir.stderr
        passed += 1

    return passed


def main() -> int:
    v_count = test_validator_cases()
    p_count = test_locking_and_publisher()
    print(f"SECURITY_AND_LOCKING_TESTS_OK: validator={v_count} publisher={p_count} total={v_count + p_count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
