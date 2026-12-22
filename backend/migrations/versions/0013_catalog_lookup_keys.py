"""Catalog lookup by title and artist (#345).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-22
"""

import re
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MAX_KEY = 500


def _key(text: str) -> str:
    # A frozen copy of the app's catalog_key, so this migration gives the
    # same result when the app's rule changes later; the next catalog import
    # rebuilds every key with the rule of that time anyway.
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    words = re.sub(r"[\W_]+", " ", unicodedata.normalize("NFC", bare).casefold())
    return " ".join(words.split())[:MAX_KEY].rstrip()


def _artist_keys(artist: str | None) -> list[str]:
    names = (artist or "").split(";") + [artist or ""]
    return list(dict.fromkeys(key for key in map(_key, names) if key))


def upgrade() -> None:
    op.add_column(
        "catalog_songs",
        sa.Column("title_key", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "catalog_songs",
        sa.Column(
            "artist_keys",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )
    # Fill the keys of songs imported before this revision, so they can be
    # found without importing the catalog again.
    connection = op.get_bind()
    songs = connection.execute(
        sa.text("SELECT wikidata_id, title, artist FROM catalog_songs")
    ).all()
    update = sa.text(
        "UPDATE catalog_songs SET title_key = :title_key, "
        "artist_keys = :artist_keys WHERE wikidata_id = :wikidata_id"
    ).bindparams(sa.bindparam("artist_keys", type_=postgresql.ARRAY(sa.Text())))
    for wikidata_id, title, artist in songs:
        connection.execute(
            update,
            {
                "title_key": _key(title),
                "artist_keys": _artist_keys(artist),
                "wikidata_id": wikidata_id,
            },
        )
    op.alter_column("catalog_songs", "title_key", server_default=None)
    op.alter_column("catalog_songs", "artist_keys", server_default=None)
    op.create_index("ix_catalog_songs_title_key", "catalog_songs", ["title_key"])


def downgrade() -> None:
    # The keys only repeat the title and artist, which stay.
    op.drop_index("ix_catalog_songs_title_key", table_name="catalog_songs")
    op.drop_column("catalog_songs", "artist_keys")
    op.drop_column("catalog_songs", "title_key")
