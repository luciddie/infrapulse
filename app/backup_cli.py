"""Trusted operator CLI. Never print decrypted configurations to stdout."""
import argparse
import json
import os
import stat
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text

from app.config import settings
from app.database import SessionLocal
from app.models.configuration_backup import ConfigurationArchive, ConfigurationBackupAttempt
from app.repositories.configuration_backups import archive_metadata, archive_envelope
from app.services.backup_crypto import decrypt_archive, load_keyring
from app.services.archive_comparison import compare_archives


def archive_view(row):
    return {
        "archive_uid": str(row.archive_uid),
        "attempt_id": str(row.attempt_id),
        "device_uid": str(row.device_uid),
        "expected_ip": row.expected_ip,
        "schema_version": row.schema_version,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat(),
        "key_id": row.key_id,
        "payload_size": row.payload_size,
    }


def attempt_view(row):
    return {
        "attempt_id": str(row.id),
        "device_uid": str(row.device_uid),
        "expected_ip": row.expected_ip,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "outcome": row.outcome,
        "error_code": row.error_code,
    }


def list_records(db, device_uid=None, *, attempts=False, limit=50, offset=0):
    if not 1 <= limit <= 200 or not 0 <= offset <= 1000000:
        raise ValueError("Invalid pagination")
    model = ConfigurationBackupAttempt if attempts else ConfigurationArchive
    identifier = model.id if attempts else model.archive_uid
    view = attempt_view if attempts else archive_view
    stmt = select(model)
    if device_uid is not None:
        stmt = stmt.where(model.device_uid == device_uid)
    rows = db.scalars(stmt.order_by(model.started_at.desc(), identifier.desc())
                      .offset(offset).limit(limit))
    return [view(row) for row in rows]


def verified_payload(db, archive_uid, keyring):
    row = db.get(ConfigurationArchive, archive_uid)
    if row is None:
        raise ValueError("Archive not found")
    payload = decrypt_archive(archive_envelope(row), archive_metadata(row), keyring)
    if len(payload) != row.payload_size:
        raise ValueError("Archive size mismatch")
    return payload


def export_private(path, payload):
    """POSIX-only: private directory, exclusive creation, no symlink following.

    The destination is explicitly plaintext. No overwrite, stdout or temp copy.
    A process crash during writing may leave an incomplete private file.
    """
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("Private export requires POSIX file permissions")
    path = Path(path)
    if not path.name or path.name in (".", ".."):
        raise ValueError("Invalid destination")
    parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    created = False
    try:
        info = os.fstat(parent_fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError("Destination directory must be private and operator-owned")
        fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=parent_fd)
        created = True
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            if created:
                os.unlink(path.name, dir_fd=parent_fd)
            raise
    finally:
        os.close(parent_fd)


def parser():
    cli = argparse.ArgumentParser(description="InfraPulse configuration archive operator tools")
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("list", "attempts"):
        command = commands.add_parser(name)
        command.add_argument("--device-uid", type=UUID)
        command.add_argument("--limit", type=int, default=50)
        command.add_argument("--offset", type=int, default=0)
    for name in ("verify", "export"):
        command = commands.add_parser(name)
        command.add_argument("archive_uid", type=UUID)
        if name == "export":
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--allow-plaintext", action="store_true", required=True,
                                 help="Explicitly authorize a private plaintext file")
    compare = commands.add_parser("compare", help="Compare two authenticated archives")
    compare.add_argument("previous_uid", type=UUID)
    compare.add_argument("current_uid", type=UUID)
    compare.add_argument("--output", type=Path)
    compare.add_argument("--allow-plaintext", action="store_true")
    return cli


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if args.command == "compare" and bool(args.output) != args.allow_plaintext:
        cli.error("compare requires --output and --allow-plaintext together")
    try:
        with SessionLocal.begin() as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            db.execute(text("SET LOCAL statement_timeout = 3000"))
            if args.command in ("list", "attempts"):
                result = list_records(db, args.device_uid, attempts=args.command == "attempts",
                                      limit=args.limit, offset=args.offset)
                print(json.dumps(result, indent=2))
                return 0
            if settings.backup_keyring_json is None:
                raise ValueError("Archive keyring required")
            keyring = load_keyring(settings.backup_keyring_json.get_secret_value())
            if args.command == "compare":
                result = compare_archives(db, args.previous_uid, args.current_uid, keyring,
                                          include_details=args.allow_plaintext)
                payload = result.detail_bytes() if args.allow_plaintext else None
            else:
                payload = verified_payload(db, args.archive_uid, keyring)
        if args.command == "compare":
            if args.allow_plaintext:
                export_private(args.output, payload)
            print(json.dumps({"previous_archive_uid": str(args.previous_uid),
                              "current_archive_uid": str(args.current_uid),
                              "status": "changed" if result.changed else "unchanged",
                              "totals": result.totals, "counts": result.counts}, indent=2))
        elif args.command == "export":
            export_private(args.output, payload)
            print("Verified archive exported to private plaintext file.")
        else:
            print("Archive authentication and digest verification successful.")
        return 0
    except Exception:
        # Never emit database exceptions (may include parameters), paths, keys or payload.
        print("Backup operator command failed; check archive, keyring, database and destination.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
