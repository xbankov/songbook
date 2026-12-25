from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Integer,
    Sequence,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.database import Base

# Every change to a synced record takes the next value, so clients can ask
# for everything after the last value they have seen.
sync_changes_seq = Sequence("sync_changes_seq", metadata=Base.metadata)


class SyncChange(Base):
    """The latest change to one synced record, for the offline sync feed.

    One row per record: a new change moves the row to a new `seq` instead of
    adding a row, so the table grows with the library, not with its history.
    """

    __tablename__ = "sync_changes"

    entity_type = Column(String(16), primary_key=True)
    entity_id = Column(UUID(as_uuid=True), primary_key=True)
    seq = Column(BigInteger, nullable=False, unique=True)
    deleted = Column(Boolean, nullable=False)
    changed_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('song', 'songbook')", name="ck_sync_changes_entity_type"
        ),
    )


class SyncState(Base):
    """The library epoch, in a single row.

    A restore moves the library and `sync_changes_seq` back in time, so every
    restore writes a new epoch; clients holding a cursor from another epoch
    must sync again from the start.
    """

    __tablename__ = "sync_state"

    id = Column(Integer, primary_key=True, default=1)
    epoch = Column(UUID(as_uuid=True), nullable=False)
    rotated_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (CheckConstraint("id = 1", name="ck_sync_state_single_row"),)


class SyncMutation(Base):
    """The result of one pushed mutation, kept so a repeat is not applied again.

    A client that lost the response to a push sends the same mutations again
    with the same ids. The stored result answers them instead.
    """

    __tablename__ = "sync_mutations"

    mutation_id = Column(UUID(as_uuid=True), primary_key=True)
    received_at = Column(DateTime(timezone=True), nullable=False)
    result = Column(JSONB, nullable=False)
