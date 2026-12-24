"""Songbook subtitle (#246).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "songbooks", sa.Column("subtitle", sa.String(length=512), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("songbooks", "subtitle")
