"""Capo per songbook entry (#247).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable with no backfill: existing entries keep following the song's
    # capo, so they render exactly as before.
    op.add_column("songbook_entries", sa.Column("capo", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("songbook_entries", "capo")
