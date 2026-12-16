"""Songbook cover image (#246).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("songbooks", sa.Column("cover_image", sa.LargeBinary()))
    op.add_column("songbooks", sa.Column("cover_image_type", sa.String(length=32)))


def downgrade() -> None:
    # Uploaded cover images are lost; the rest of each songbook stays.
    op.drop_column("songbooks", "cover_image_type")
    op.drop_column("songbooks", "cover_image")
