"""Soft delete for songs and songbooks (#71).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ("songs", "songbooks"):
        op.add_column(
            table, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    # Without the column a deleted record is an ordinary one again. Removing
    # the rows instead would destroy data that a downgrade must keep, so they
    # come back, and the feed has to say so.
    for entity_type, table in (("song", "songs"), ("songbook", "songbooks")):
        op.execute(
            "UPDATE sync_changes SET deleted = false, changed_at = now(), "
            "seq = nextval('sync_changes_seq') "
            f"WHERE entity_type = '{entity_type}' AND entity_id IN "
            f"(SELECT id FROM {table} WHERE deleted_at IS NOT NULL)"
        )
        op.drop_column(table, "deleted_at")
