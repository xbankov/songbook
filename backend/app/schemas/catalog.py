import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.song import SongOut
from app.services.catalog import WIKIDATA_ID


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


class SpotifyTrackOut(BaseModel):
    """A catalog song offered or attached as a song's Spotify link."""

    model_config = ConfigDict(from_attributes=True)

    wikidata_id: str
    title: str
    artist: str | None
    spotify_track_id: str


class SpotifyLookupOut(BaseModel):
    """The result of a Spotify link lookup for a library song.

    `found` is set when a track was attached; otherwise `candidates` holds
    up to three tracks to choose from, and may be empty.
    """

    song: SongOut
    found: SpotifyTrackOut | None = None
    candidates: list[SpotifyTrackOut] = Field(default_factory=list)


class SpotifyLinkChoice(BaseModel):
    """The catalog song the user picked as a song's Spotify link."""

    wikidata_id: str = Field(pattern=f"^{WIKIDATA_ID.pattern}$")


class YoutubeVideoOut(BaseModel):
    """A catalog song offered or attached as a song's YouTube video."""

    model_config = ConfigDict(from_attributes=True)

    wikidata_id: str
    title: str
    artist: str | None
    youtube_video_id: str


class YoutubeSuggestionsOut(BaseModel):
    """The result of a YouTube video lookup for a library song.

    `found` is set when a video was attached; otherwise `candidates` holds
    up to three videos to choose from, and may be empty. `search_url` opens
    a YouTube search for the song, for when none of them is right.
    """

    song: SongOut
    found: YoutubeVideoOut | None = None
    candidates: list[YoutubeVideoOut] = Field(default_factory=list)
    search_url: str


class YoutubeVideoChoice(BaseModel):
    """The catalog song the user picked as a song's YouTube video."""

    wikidata_id: str = Field(pattern=f"^{WIKIDATA_ID.pattern}$")
