#!/usr/bin/env python3
"""Publish staged InfraPulse configuration while continuously holding deploy.lock."""

import argparse
import fcntl
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path


MANAGED_FILES = [
    ("scripts/deploy/lib.sh", 0o755),
    ("scripts/deploy/deploy.sh", 0o755),
    ("scripts/deploy/rollback.sh", 0o755),
    (".env", 0o600),
    ("compose.yml", 0o644),
    ("compose.deploy.yml", 0o644),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Publish staged InfraPulse config under deploy.lock.")
    parser.add_argument("--staging-dir", required=True)
    parser.add_argument("--deploy-root", required=True)
    parser.add_argument("--upstream-compose", required=True)
    parser.add_argument("--validator-script", required=True)
    parser.add_argument("--project-name", required=True)
    parser.add_argument("--port-app", type=int, required=True)
    parser.add_argument("--port-postgres", type=int, required=True)
    parser.add_argument("--port-prometheus", type=int, required=True)
    parser.add_argument("--port-grafana", type=int, required=True)
    parser.add_argument("--port-alertmanager", type=int, required=True)
    parser.add_argument("--inject-fail-after-first", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--inject-fail-before-prune", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args()


def reject_symlinks(path: Path) -> None:
    if path.is_symlink():
        raise SystemExit(f"Refusing symlink path: {path}")


def ensure_no_symlink_tree(root: Path) -> None:
    if not root.exists():
        return
    reject_symlinks(root)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        for d in dirnames:
            reject_symlinks(dp / d)
        for f in filenames:
            reject_symlinks(dp / f)


def read_env_password(env_path: Path) -> str | None:
    if not env_path.exists():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("POSTGRES_PASSWORD="):
            return line.split("=", 1)[1]
    return None


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fsync_dir(dir_path: Path) -> None:
    fd = os.open(str(dir_path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_exclusive_atomic(dst: Path, data: bytes, mode: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.tmp.", dir=str(dst.parent))
    tmp_path = Path(tmp_name)
    try:
        try:
            view = memoryview(data)
            written = 0
            while written < len(data):
                written += os.write(fd, view[written:])
            os.fchmod(fd, mode)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp_path, dst)
        fsync_dir(dst.parent)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def collect_staged_pairs(staging_dir: Path) -> list[tuple[str, int]]:
    pairs = list(MANAGED_FILES)
    mon_root = staging_dir / "monitoring"
    if mon_root.exists():
        for dirpath, _, filenames in os.walk(mon_root, followlinks=False):
            dp = Path(dirpath)
            for fname in sorted(filenames):
                full = dp / fname
                rel = full.relative_to(staging_dir).as_posix()
                mode = stat.S_IMODE(full.stat().st_mode)
                pairs.append((rel, mode))
    return pairs


def sync_file_if_changed(src: Path, dst: Path, mode: int) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        reject_symlinks(dst)
        st = dst.lstat()
        if not stat.S_ISREG(st.st_mode):
            raise SystemExit(f"Refusing non-regular destination file: {dst}")
        cur_mode = stat.S_IMODE(st.st_mode)
        if file_sha256(src) == file_sha256(dst) and cur_mode == mode:
            return False

    write_exclusive_atomic(dst, src.read_bytes(), mode)
    return True


def list_stale_monitoring(staging_dir: Path, deploy_root: Path) -> tuple[list[Path], list[Path]]:
    staged_mon = staging_dir / "monitoring"
    live_mon = deploy_root / "monitoring"
    if not live_mon.exists():
        return [], []

    expected_files: set[str] = set()
    expected_dirs: set[str] = set()
    if staged_mon.exists():
        for dirpath, dirnames, filenames in os.walk(staged_mon, followlinks=False):
            dp = Path(dirpath)
            for dname in dirnames:
                expected_dirs.add((dp / dname).relative_to(staged_mon).as_posix())
            for fname in filenames:
                expected_files.add((dp / fname).relative_to(staged_mon).as_posix())

    stale_files: list[Path] = []
    stale_dirs: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(live_mon, topdown=False, followlinks=False):
        dp = Path(dirpath)
        for fname in sorted(filenames):
            full = dp / fname
            reject_symlinks(full)
            rel = full.relative_to(live_mon).as_posix()
            if rel not in expected_files:
                stale_files.append(full)
        for dname in sorted(dirnames):
            dpath = dp / dname
            reject_symlinks(dpath)
            rel_d = dpath.relative_to(live_mon).as_posix()
            if rel_d not in expected_dirs:
                stale_dirs.append(dpath)
    return stale_files, stale_dirs


def prune_stale_monitoring(staging_dir: Path, deploy_root: Path) -> list[str]:
    live_mon = deploy_root / "monitoring"
    stale_files, stale_dirs = list_stale_monitoring(staging_dir, deploy_root)
    removed: list[str] = []
    touched_parents: set[Path] = set()
    for full in stale_files:
        rel = full.relative_to(live_mon).as_posix()
        full.unlink()
        touched_parents.add(full.parent)
        removed.append(f"removed:monitoring/{rel}")
    for dpath in stale_dirs:
        if dpath.exists() and not any(dpath.iterdir()):
            dpath.rmdir()
            touched_parents.add(dpath.parent)
    for parent in sorted(touched_parents, key=lambda p: len(p.parts), reverse=True):
        if parent.exists():
            fsync_dir(parent)
    return removed


def run_compose_validator(args: argparse.Namespace, target_root: Path) -> None:
    val_cmd = [
        sys.executable,
        args.validator_script,
        "--upstream-compose",
        args.upstream_compose,
        "--deploy-root",
        str(target_root),
        "--project-name",
        args.project_name,
        "--port-app",
        str(args.port_app),
        "--port-postgres",
        str(args.port_postgres),
        "--port-prometheus",
        str(args.port_prometheus),
        "--port-grafana",
        str(args.port_grafana),
        "--port-alertmanager",
        str(args.port_alertmanager),
    ]
    res = subprocess.run(val_cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise SystemExit(f"Compose validation failed for {target_root}: {res.stderr.strip() or res.stdout.strip()}")


def main() -> int:
    args = parse_args()
    staging_dir = Path(args.staging_dir)
    deploy_root = Path(args.deploy_root)

    reject_symlinks(deploy_root)
    for sub in ("locks", "state", "backups", "logs", "scripts", "scripts/deploy", "monitoring"):
        sub_path = deploy_root / sub
        if sub_path.exists():
            reject_symlinks(sub_path)
    ensure_no_symlink_tree(deploy_root / "monitoring")
    ensure_no_symlink_tree(deploy_root / "scripts")

    lock_dir = deploy_root / "locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(lock_dir, 0o700)
    lock_file = lock_dir / "deploy.lock"
    reject_symlinks(lock_file)

    state_dir = deploy_root / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(state_dir, 0o700)
    pending_marker = state_dir / "config_publication.pending"
    reject_symlinks(pending_marker)

    changed_files: list[str] = []
    with open(lock_file, "a+", encoding="utf-8") as lock_fh:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SystemExit(
                f"Another deployment or rollback holds lock {lock_file}; aborting configuration update."
            ) from exc

        # Prevent silent PostgreSQL credential rotation on an initialized environment
        live_env = deploy_root / ".env"
        staged_env = staging_dir / ".env"
        if live_env.exists() and (state_dir / "release.json").exists():
            old_pw = read_env_password(live_env)
            new_pw = read_env_password(staged_env)
            if old_pw is not None and new_pw is not None and old_pw != new_pw:
                raise SystemExit(
                    "Refusing to rotate POSTGRES_PASSWORD on an initialized environment without an explicit rotation procedure."
                )

        # Validate staged effective Compose configuration BEFORE mutating any live file
        run_compose_validator(args, staging_dir)

        staged_pairs = collect_staged_pairs(staging_dir)
        pending_exists = pending_marker.exists()
        needs_sync = any(
            not (deploy_root / rel).exists()
            or (deploy_root / rel).is_symlink()
            or not stat.S_ISREG((deploy_root / rel).lstat().st_mode)
            or file_sha256(staging_dir / rel) != file_sha256(deploy_root / rel)
            or stat.S_IMODE((deploy_root / rel).lstat().st_mode) != mode
            for rel, mode in staged_pairs
        )

        stale_files, stale_dirs = list_stale_monitoring(staging_dir, deploy_root)
        needs_prune = bool(stale_files or stale_dirs)

        # Write durable pending marker before any live mutation; keep it if interrupted
        if needs_sync or needs_prune or pending_exists:
            marker_payload = json.dumps({"status": "pending", "pid": os.getpid()}).encode("utf-8")
            write_exclusive_atomic(pending_marker, marker_payload, 0o600)

        for idx, (rel, mode) in enumerate(staged_pairs):
            src = staging_dir / rel
            dst = deploy_root / rel
            if sync_file_if_changed(src, dst, mode):
                changed_files.append(rel)
            if args.inject_fail_after_first and idx == 0:
                raise SystemExit("Injected failure during configuration publication.")

        if args.inject_fail_before_prune:
            raise SystemExit("Injected failure before stale monitoring prune.")

        changed_files.extend(prune_stale_monitoring(staging_dir, deploy_root))

        # Re-validate live configuration under deploy.lock before clearing the pending marker
        run_compose_validator(args, deploy_root)
        if pending_marker.exists():
            pending_marker.unlink()
            fsync_dir(pending_marker.parent)

    print(json.dumps({"changed": len(changed_files) > 0, "changed_files": changed_files}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
