"""Add the setting that finds Spotify links for new songs (#346).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # On by default: the lookup reads only the local catalog and attaches a
    # link only when the match is certain.
    op.add_column(
        "settings",
        sa.Column(
            "find_spotify_links",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("settings", "find_spotify_links")
