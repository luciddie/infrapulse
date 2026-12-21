"""Regression tests for stale NetworkAgent status synchronization and heartbeat age."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.database import SessionLocal
from app.models.network_agent import NetworkAgent
from app.repositories import network_agents as agent_repo
from app.services.monitoring_scheduler import run_scheduler_tick


def test_stale_agent_marked_offline_on_scheduler_tick():
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        stale = NetworkAgent(
            name="stale-agent-test",
            agent_uid=uuid4(),
            token_hash=agent_repo.hash_agent_token("tok-stale-1"),
            status="online",
            allowed_cidrs="192.168.0.0/20",
            last_heartbeat_at=now - timedelta(days=5),
        )
        db.add(stale)
        db.commit()
        db.refresh(stale)

        serialized = agent_repo.serialize_agent(stale, now=now)
        assert serialized["status"] == "offline"
        assert serialized["heartbeat_age_seconds"] >= 5 * 86400

        run_scheduler_tick(db, now=now)
        db.commit()
        db.refresh(stale)
        assert stale.status == "offline"
