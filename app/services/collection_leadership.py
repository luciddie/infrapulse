"""Dedicated, non-pooled PostgreSQL session for scheduler leadership."""
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.config import settings

# Two signed int32 keys reserved for InfraPulse collection scheduling.
_LOCK = {"namespace": 0x49504652, "purpose": 170}


@contextmanager
def advisory_leadership(*, purpose: int):
    """Yield a leadership probe, or None if another session owns the lock.

    Never reconnect and silently reacquire inside a lease. Closing the physical
    connection releases its session locks even if explicit unlock fails.
    """
    if purpose not in (170, 174):
        raise ValueError("Unsupported scheduler leadership purpose")
    lock = {**_LOCK, "purpose": purpose}
    engine = create_engine(settings.database_url, poolclass=NullPool,
        isolation_level="AUTOCOMMIT", connect_args={
            "connect_timeout": 3,
            "options": "-c statement_timeout=3000 -c lock_timeout=3000",
            "keepalives": 1, "keepalives_idle": 10,
            "keepalives_interval": 3, "keepalives_count": 3,
            "tcp_user_timeout": 10000,
        })
    try:
        with engine.connect() as conn:
            acquired = conn.execute(text(
                "SELECT pg_try_advisory_lock(:namespace, :purpose)"), lock).scalar_one()
            if not acquired:
                yield None
                return

            backend_pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
            # Capture the original physical session; SQLAlchemy can reconnect
            # after invalidation, which must never count as continuing leadership.
            physical = conn.connection.driver_connection
            lost = False

            def owns_lock():
                nonlocal lost
                if lost or conn.closed or conn.invalidated:
                    lost = True
                    return False
                try:
                    if conn.connection.driver_connection is not physical:
                        lost = True
                        return False
                    owns = conn.execute(text("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_locks
                            WHERE locktype = 'advisory'
                              AND pid = pg_backend_pid()
                              AND pid = :pid AND granted
                              AND classid = :namespace
                              AND objid = :purpose AND objsubid = 2
                        )
                    """), {**lock, "pid": backend_pid}).scalar_one()
                    lost = not owns
                except Exception:
                    lost = True
                return not lost

            try:
                yield owns_lock
            finally:
                # A non-pooled connection is closed, not returned to a pool.
                # No unlock query on a potentially reconnected session.
                if owns_lock():
                    try:
                        conn.execute(text("SELECT pg_advisory_unlock(:namespace, :purpose)"), lock)
                    except Exception:
                        pass
    finally:
        engine.dispose()


def collection_leadership():
    return advisory_leadership(purpose=170)


def retention_leadership():
    return advisory_leadership(purpose=174)
