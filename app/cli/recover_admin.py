"""Local administrator account recovery and session maintenance CLI.

Usage (inside backend container or local environment with DB access):
    python -m app.cli.recover_admin --username admin --reset-password
    python -m app.cli.recover_admin --username admin --unlock
    python -m app.cli.recover_admin --cleanup-sessions
"""
import argparse
from datetime import datetime, timezone
import getpass
import os
import sys

from app.database import SessionLocal
from app.models.auth import UserSession
from app.services import auth as auth_service


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="InfraPulse local administrator account recovery"
    )
    parser.add_argument("--username", help="Target administrator username")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Prompt for a new password, unlock account, and revoke active sessions",
    )
    parser.add_argument(
        "--password-env",
        help="Read new password from the named environment variable instead of prompting",
    )
    parser.add_argument(
        "--unlock",
        action="store_true",
        help="Clear lockout and failed login attempts without changing password",
    )
    parser.add_argument(
        "--cleanup-sessions",
        action="store_true",
        help="Delete expired and old revoked sessions from PostgreSQL",
    )
    args = parser.parse_args(argv)

    if not (args.reset_password or args.unlock or args.cleanup_sessions):
        parser.error("Specify --reset-password, --unlock, or --cleanup-sessions")

    with SessionLocal() as db:
        if args.cleanup_sessions:
            removed = auth_service.cleanup_expired_sessions(db)
            db.commit()
            print(f"Cleaned up {removed} expired/revoked session(s).")
            if not (args.reset_password or args.unlock):
                return 0

        if not args.username:
            parser.error("--username is required for --reset-password or --unlock")

        user = auth_service.get_user_by_username(db, args.username)
        if user is None:
            print(f"User '{args.username.strip().lower()}' not found.", file=sys.stderr)
            return 1

        now = datetime.now(timezone.utc)
        if args.reset_password:
            if args.password_env:
                new_password = os.environ.get(args.password_env, "")
            else:
                new_password = getpass.getpass("New administrator password: ")
                confirm = getpass.getpass("Confirm new password: ")
                if new_password != confirm:
                    print("Passwords do not match.", file=sys.stderr)
                    return 1
            try:
                auth_service.validate_password_strength(new_password)
            except ValueError as exc:
                print(f"Invalid password: {exc}", file=sys.stderr)
                return 1

            user.password_hash = auth_service.hash_password(new_password)
            user.password_changed_at = now
            user.failed_login_attempts = 0
            user.locked_until = None
            user.is_active = True
            user.updated_at = now
            revoked = (
                db.query(UserSession)
                .filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                .update({"revoked_at": now}, synchronize_session=False)
            )
            auth_service.record_auth_audit(
                db,
                "admin_recovery",
                username=user.username,
                user_id=user.id,
                detail=f"Local CLI password reset; {revoked} session(s) revoked",
            )
            db.commit()
            print(f"Password reset for '{user.username}'; revoked {revoked} active session(s).")
            return 0

        if args.unlock:
            user.failed_login_attempts = 0
            user.locked_until = None
            user.is_active = True
            user.updated_at = now
            auth_service.record_auth_audit(
                db,
                "admin_unlock",
                username=user.username,
                user_id=user.id,
                detail="Local CLI account unlock",
            )
            db.commit()
            print(f"Account '{user.username}' unlocked.")
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
