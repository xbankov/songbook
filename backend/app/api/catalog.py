"""Lookups in the open song metadata catalog, and adding its songs."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status

from app.dependencies import DbSession
from app.models.catalog import CatalogSong
from app.models.song import Song
from app.schemas.catalog import CatalogGenreOut, CatalogSongOut, DiscoverSongOut
from app.schemas.song import SongOut
from app.services.catalog import (
    MAX_GENRE,
    MAX_TEXT,
    WIKIDATA_ID,
    catalog_genres,
    find_catalog_song,
    find_library_matches,
    song_from_catalog,
    top_catalog_songs,
)

router = APIRouter(prefix="/api/catalog", tags=["catalog"])

EMPTY_CATALOG_HINT = (
    "If the catalog is empty, import it with `python -m app.catalog import`."
)
WikidataId = Annotated[str, Path(pattern=f"^{WIKIDATA_ID.pattern}$")]


@router.get("/match", response_model=CatalogSongOut)
async def match_catalog_song(
    title: Annotated[str, Query(min_length=1, max_length=MAX_TEXT)],
    db: DbSession,
    artist: Annotated[str | None, Query(max_length=MAX_TEXT)] = None,
) -> CatalogSong:
    """The best known catalog song with this title (and artist, when given)."""
    song = await find_catalog_song(db, title, artist)
    if song is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No catalog song matches this title and artist. {EMPTY_CATALOG_HINT}",
        )
    return song


@router.get("/genres")
async def list_catalog_genres(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[CatalogGenreOut]:
    """The genres with the most songs; empty while no catalog is imported."""
    genres = await catalog_genres(db, limit)
    return [CatalogGenreOut(name=name, song_count=count) for name, count in genres]


@router.get("/songs")
async def list_top_catalog_songs(
    db: DbSession,
    genre: Annotated[str | None, Query(min_length=1, max_length=MAX_GENRE)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> list[DiscoverSongOut]:
    """The best known songs, of one genre when given, marked when in the library."""
    songs = await top_catalog_songs(db, genre, limit)
    matches = await find_library_matches(db, songs)
    return [
        DiscoverSongOut.model_validate(song).model_copy(
            update={"library_song_id": matches.get(song.wikidata_id)}
        )
        for song in songs
    ]


@router.post(
    "/songs/{wikidata_id}/library",
    response_model=SongOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_catalog_song_to_library(
    wikidata_id: WikidataId,
    db: DbSession,
) -> Song:
    """Add a catalog song to the library as a song without chords.

    It gets the catalog's title, artist and listening links; nothing is
    fetched from chord sites.
    """
    song = await db.get(CatalogSong, wikidata_id)
    if song is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"The catalog has no song {wikidata_id}. {EMPTY_CATALOG_HINT}",
        )
    if await find_library_matches(db, [song]):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f'"{song.title}" is already in your library.',
        )
    library_song = song_from_catalog(song)
    db.add(library_song)
    await db.flush()
    db.add(library_song.current_version())
    await db.flush()
    await db.refresh(library_song)
    return library_song
