import uuid

from pydantic import BaseModel, ConfigDict


class CatalogSongOut(BaseModel):
    """A catalog song with the identifiers needed for its listening links."""

    model_config = ConfigDict(from_attributes=True)

    wikidata_id: str
    title: str
    artist: str | None
    release_year: int | None
    genres: list[str]
    spotify_track_id: str | None
    youtube_video_id: str | None
    isrc: str | None
    musicbrainz_recording_id: uuid.UUID | None
    popularity: int | None


class CatalogGenreOut(BaseModel):
    """A genre of the catalog and how many songs have it."""

    name: str
    song_count: int


class DiscoverSongOut(CatalogSongOut):
    """A catalog song, with the library song it matches when there is one."""

    library_song_id: uuid.UUID | None = None
