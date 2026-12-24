"""Index catalog songs by genre (#348).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A GIN index answers "songs with this genre" without reading the whole
    # catalog, so the most popular songs of a genre load quickly.
    op.create_index(
        "ix_catalog_songs_genres",
        "catalog_songs",
        ["genres"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_catalog_songs_genres", table_name="catalog_songs")
