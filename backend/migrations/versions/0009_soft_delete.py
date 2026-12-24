"""Soft delete for songs and songbooks (#71).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("songs", "songbooks"):
        op.add_column(
            table, sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    # Without the column a deleted record is an ordinary one again. Removing
    # the rows instead would destroy data that a downgrade must keep, so they
    # come back, and the feed has to say so. Songs move first, so a client that
    # applies changes in order has them before a songbook names them.
    _mark_live("song", "SELECT id FROM songs WHERE deleted_at IS NOT NULL")
    # A songbook also changes when its entry for a deleted song comes back.
    _mark_live(
        "songbook",
        "SELECT id FROM songbooks WHERE deleted_at IS NOT NULL "
        "UNION SELECT songbook_entries.songbook_id FROM songbook_entries "
        "JOIN songs ON songs.id = songbook_entries.song_id "
        "WHERE songs.deleted_at IS NOT NULL",
    )
    for table in ("songs", "songbooks"):
        op.drop_column(table, "deleted_at")


def _mark_live(entity_type: str, ids_query: str) -> None:
    """Give the feed rows of the selected records a new seq, as not deleted."""
    op.execute(
        "UPDATE sync_changes SET deleted = false, "  # noqa: S608  fixed names
        "changed_at = now(), seq = nextval('sync_changes_seq') "
        f"WHERE entity_type = '{entity_type}' AND entity_id IN ({ids_query})"
    )
