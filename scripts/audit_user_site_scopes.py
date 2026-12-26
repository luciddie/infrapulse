"""Pre/post-upgrade user site-scope reconciliation helper for InfraPulse v2.0.2 -> v2.3.0-rc.10+."""

from __future__ import annotations

import json
import sys
from sqlalchemy import func, select
from app.database import SessionLocal
from app.models.auth import User
from app.models.site import UserSiteScope


def audit_user_site_access() -> dict:
    """List all users, their role, site_scoped mode, assigned sites, and whether site assignment is required."""
    with SessionLocal() as db:
        users = list(db.scalars(select(User).order_by(User.id.asc())).all())
        counts = dict(
            db.execute(
                select(UserSiteScope.user_id, func.count(UserSiteScope.id)).group_by(UserSiteScope.user_id)
            ).all()
        )
        rows = []
        requires_assignment = []
        for u in users:
            assigned_cnt = int(counts.get(u.id, 0))
            is_admin = u.role == "admin"
            effective_mode = (
                "admin_global"
                if is_admin
                else ("explicit_global" if not u.site_scoped else ("site_scoped" if assigned_cnt > 0 else "locked_empty_0_sites"))
            )
            needs_sites = (not is_admin) and bool(u.site_scoped) and assigned_cnt == 0 and bool(u.is_active)
            entry = {
                "user_id": u.id,
                "username": u.username,
                "role": u.role,
                "is_active": u.is_active,
                "site_scoped": bool(u.site_scoped),
                "assigned_sites_count": assigned_cnt,
                "effective_access": effective_mode,
                "requires_site_assignment": needs_sites,
            }
            rows.append(entry)
            if needs_sites:
                requires_assignment.append(u.username)
        return {
            "total_users": len(rows),
            "requires_site_assignment_count": len(requires_assignment),
            "requires_site_assignment_users": requires_assignment,
            "users": rows,
        }


if __name__ == "__main__":
    print(json.dumps(audit_user_site_access(), indent=2))
    sys.exit(0)
