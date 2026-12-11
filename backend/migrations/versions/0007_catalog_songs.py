"""Song metadata catalog (#345).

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
    # Starts empty: the catalog is downloaded later by its import command.
    op.create_table(
        "catalog_songs",
        sa.Column("wikidata_id", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("artist", sa.String(length=500), nullable=True),
        sa.Column("release_year", sa.SmallInteger(), nullable=True),
        sa.Column("genres", postgresql.ARRAY(sa.String(length=100)), nullable=False),
        sa.Column("spotify_track_id", sa.String(length=22), nullable=True),
        sa.Column("youtube_video_id", sa.String(length=11), nullable=True),
        sa.Column("isrc", sa.String(length=12), nullable=True),
        sa.Column(
            "musicbrainz_recording_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("popularity", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("wikidata_id"),
    )


def downgrade() -> None:
    op.drop_table("catalog_songs")
