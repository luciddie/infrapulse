"""Store observations in the caller's transaction; duplicates are immutable."""
from datetime import datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.interface_sample import InterfaceSample


def record_interface_sample(db: Session, *, interface_id: int, collected_at: datetime, **fields) -> None:
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("Sample timestamp must be timezone-aware")
    statement = insert(InterfaceSample).values(
        interface_id=interface_id, collected_at=collected_at, **fields,
    ).on_conflict_do_nothing(constraint="uq_interface_sample_time")
    db.execute(statement)
