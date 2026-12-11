"""Sync change feed and library epoch (#71).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence("sync_changes_seq")))
    op.create_table(
        "sync_changes",
        sa.Column("entity_type", sa.String(length=16), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "entity_type IN ('song', 'songbook')", name="ck_sync_changes_entity_type"
        ),
        sa.PrimaryKeyConstraint("entity_type", "entity_id"),
        sa.UniqueConstraint("seq"),
    )
    op.create_table(
        "sync_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("epoch", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_sync_state_single_row"),
        sa.PrimaryKeyConstraint("id"),
    )
    # Every existing record gets a row, so the first pull after the upgrade
    # returns the whole library. Songs come first, so a client that applies
    # changes in order has every song before a songbook names it.
    op.execute(
        "INSERT INTO sync_changes (entity_type, entity_id, seq, deleted, changed_at) "
        "SELECT 'song', id, nextval('sync_changes_seq'), false, updated_at "
        "FROM (SELECT id, updated_at FROM songs ORDER BY updated_at, id) AS s"
    )
    op.execute(
        "INSERT INTO sync_changes (entity_type, entity_id, seq, deleted, changed_at) "
        "SELECT 'songbook', id, nextval('sync_changes_seq'), false, updated_at "
        "FROM (SELECT id, updated_at FROM songbooks ORDER BY updated_at, id) AS b"
    )
    # gen_random_uuid() is built into PostgreSQL 13 and later.
    op.execute(
        "INSERT INTO sync_state (id, epoch, rotated_at) "
        "VALUES (1, gen_random_uuid(), now())"
    )


def downgrade() -> None:
    op.drop_table("sync_state")
    op.drop_table("sync_changes")
    op.execute(sa.schema.DropSequence(sa.Sequence("sync_changes_seq")))
