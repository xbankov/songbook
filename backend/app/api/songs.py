"""Song create, read, update and delete, plus listing, transpose and key analysis."""

import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from app.database import get_db
from app.dependencies import load_song, load_song_for_update
from app.models.song import Song, SongSource
from app.models.tag import Tag, song_tags
from app.schemas.song import SongCreate, SongOut, SongSourceOut, SongUpdate
from app.services.converters import (
    METADATA_TAGS,
    absorb_chordpro_metadata,
    transpose_chordpro_body,
    transpose_key,
)
from app.services.music_theory import SongModel, analyze_key
from app.services.spotify_links import find_links_for_new_songs
from app.services.tags import resolve_tags
from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

router = APIRouter(prefix="/api/songs", tags=["songs"])


SongSort = Literal["title", "artist", "created_at", "updated_at"]
# An explicit map, not getattr on the model: a free lookup would also accept
# relationships and SQLAlchemy internals such as `metadata`.
SORT_COLUMNS = {
    "title": Song.title,
    "artist": Song.artist,
    "created_at": Song.created_at,
    "updated_at": Song.updated_at,
}


@dataclass(frozen=True)
class SongListQuery:
    """The query parameters of the song list."""

    search: Annotated[str | None, Query()] = None
    artist: Annotated[str | None, Query()] = None
    tag: Annotated[str | None, Query()] = None
    difficulty: Annotated[str | None, Query()] = None
    genre: Annotated[str | None, Query()] = None
    letter: Annotated[
        str | None, Query(min_length=1, max_length=1, pattern=r"^[A-Za-z#]$")
    ] = None
    sort: Annotated[SongSort, Query()] = "updated_at"
    order: Annotated[Literal["asc", "desc"], Query()] = "desc"
    limit: Annotated[int, Query(ge=1, le=200)] = 50
    offset: Annotated[int, Query(ge=0)] = 0

    def conditions(self) -> Iterator[ColumnElement[bool]]:
        """What a song must match to be listed."""
        yield Song.deleted_at.is_(None)
        if self.search:
            pattern = f"%{self.search}%"
            yield Song.title.ilike(pattern) | Song.artist.ilike(pattern)
        if self.artist:
            yield Song.artist.ilike(f"%{self.artist}%")
        if self.tag:
            yield _has_tag(self.tag.strip())
        if self.difficulty:
            yield _has_tag(f"difficulty:{self.difficulty.strip().lower()}")
        if self.genre:
            yield _has_tag(f"genre:{self.genre.strip().lower()}")
        if self.letter == "#":
            yield Song.title.op("!~")("^[A-Za-z]")
        elif self.letter:
            yield Song.title.ilike(f"{self.letter}%")


def _has_tag(name: str) -> ColumnElement[bool]:
    return exists(
        select(1)
        .select_from(song_tags.join(Tag, Tag.id == song_tags.c.tag_id))
        .where(song_tags.c.song_id == Song.id, Tag.name == name)
    )


@router.get("", response_model=list[SongOut])
async def list_songs(
    response: Response,
    params: SongListQuery = Depends(),
    db: AsyncSession = Depends(get_db),
) -> list[Song]:
    sort_col = SORT_COLUMNS[params.sort]
    ordering = (
        (sort_col.asc(), Song.id.asc())
        if params.order == "asc"
        else (sort_col.desc(), Song.id.desc())
    )
    result = await db.execute(
        select(Song, func.count().over().label("total"))
        .where(*params.conditions())
        .order_by(*ordering)
        .offset(params.offset)
        .limit(params.limit)
    )
    rows = result.all()
    total = rows[0][1] if rows else 0
    response.headers["X-Total-Count"] = str(total)
    return [row[0] for row in rows]


@router.post("", response_model=SongOut, status_code=status.HTTP_201_CREATED)
async def create_song(body: SongCreate, db: AsyncSession = Depends(get_db)) -> Song:
    tags = await resolve_tags(db, body.tags)
    # A pasted body may carry {title}/{artist}/{capo}/{key}: move them into
    # the fields the request left unset. The default capo 0 means "not set".
    clean_body, fields = absorb_chordpro_metadata(
        body.body,
        {
            "title": body.title,
            "artist": body.artist,
            "capo": body.capo or None,
            "key": body.key,
        },
    )
    song = Song(
        title=fields["title"],
        artist=fields["artist"],
        capo=fields["capo"] or 0,
        key=fields["key"] or None,
        body=clean_body,
        metadata_=body.metadata,
        tags=tags,
    )
    db.add(song)
    await db.flush()
    await db.refresh(song)

    db.add(song.current_version())
    await find_links_for_new_songs(db, [song])
    await db.flush()
    await db.refresh(song)
    return song


@router.get(
    "/{song_id}/sources",
    response_model=list[SongSourceOut],
    dependencies=[Depends(load_song)],
)
async def list_song_sources(
    song_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Sequence[SongSource]:
    result = await db.execute(
        select(SongSource)
        .where(SongSource.song_id == song_id)
        .order_by(SongSource.fetched_at.desc(), SongSource.id.asc())
    )
    return result.scalars().all()


@router.get("/{song_id}", response_model=SongOut)
async def get_song(song: Song = Depends(load_song)) -> Song:
    return song


@router.put("/{song_id}", response_model=SongOut)
async def update_song(
    body: SongUpdate,
    song: Song = Depends(load_song_for_update),
    db: AsyncSession = Depends(get_db),
) -> Song:
    data = body.model_dump(exclude_none=True, by_alias=True)
    for field in ("title", "artist"):
        if field in data and not data[field].strip():
            del data[field]
    if "body" in data:
        # A pasted body may carry metadata tags. Fields sent with the request
        # win, then the song's stored fields; a tag only fills an unset field.
        data["body"], resolved = absorb_chordpro_metadata(
            data["body"],
            {tag: data.get(tag, getattr(song, tag)) for tag in METADATA_TAGS},
        )
        data.update({k: v for k, v in resolved.items() if v is not None})
    tag_names = data.pop("tags", None)
    for field, value in data.items():
        setattr(song, field, value)
    if tag_names is not None:
        song.tags = await resolve_tags(db, tag_names)

    song.version += 1
    db.add(song.current_version())
    await db.flush()
    await db.refresh(song)
    return song


@router.delete("/{song_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_song(
    song: Song = Depends(load_song_for_update),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Mark the song deleted; its row, versions, tabs and entries stay stored.

    Sync clients learn of the delete from the row, and a later change from
    one of them can bring the whole song back.
    """
    song.deleted_at = datetime.now(UTC)
    await db.flush()


@router.get("/{song_id}/analyze")
async def analyze_song(song: Song = Depends(load_song)) -> dict[str, Any]:
    model = SongModel.from_chordpro(song.body)
    analysis = analyze_key(model)
    if analysis is None:
        return {
            "suggested_key": None,
            "confidence": None,
            "method": None,
            "key_type": None,
            "chord_count": 0,
            "key_chords": [],
            "chords": [],
        }
    return analysis


@router.get("/{song_id}/transpose", response_model=SongOut)
async def transpose_song(
    interval: int = Query(..., description="Semitones to transpose"),
    song: Song = Depends(load_song_for_update),
    db: AsyncSession = Depends(get_db),
) -> Song:
    # Transpose the stored text instead of round-tripping it through SongModel,
    # which drops directives such as {comment} and {tempo}.
    song.body = transpose_chordpro_body(song.body, interval)
    song.key = transpose_key(song.key, interval)
    song.version += 1
    db.add(song.current_version())
    await db.flush()
    await db.refresh(song)
    return song
