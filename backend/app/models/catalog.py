from sqlalchemy import Column, Index, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID

from app.database import Base


class CatalogSong(Base):
    """One song of the open metadata catalog, used to find listening links.

    The rows come only from the catalog import, which replaces them all at
    once, so nothing else in the database refers to them.
    """

    __tablename__ = "catalog_songs"
    __table_args__ = (
        Index("ix_catalog_songs_title_key", "title_key"),
        # Finds the songs of one genre (`genres @> ARRAY[...]`) for Discover.
        Index("ix_catalog_songs_genres", "genres", postgresql_using="gin"),
    )

    # The Wikidata item (for example "Q123"): stable across catalog releases.
    wikidata_id = Column(String(16), primary_key=True)
    title = Column(String(500), nullable=False)
    artist = Column(String(500), nullable=True)
    release_year = Column(SmallInteger, nullable=True)
    genres = Column(ARRAY(String(100)), nullable=False)
    spotify_track_id = Column(String(22), nullable=True)
    youtube_video_id = Column(String(11), nullable=True)
    isrc = Column(String(12), nullable=True)
    musicbrainz_recording_id = Column(UUID(as_uuid=True), nullable=True)
    # How well known the song is: the number of Wikipedia articles about it.
    popularity = Column(Integer, nullable=True)
    # The title and each performer reduced by `catalog_key`, so a lookup
    # ignores case, accents and punctuation and still uses the index.
    title_key = Column(Text, nullable=False)
    artist_keys = Column(ARRAY(Text), nullable=False)
