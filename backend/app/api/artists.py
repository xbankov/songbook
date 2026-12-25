from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.dependencies import DbSession
from app.models.song import Song
from app.schemas.song import SongOut

router = APIRouter(prefix="/api/artists", tags=["artists"])


@router.get("")
async def list_artists(
    db: DbSession,
    search: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[dict[str, Any]]:
    query = select(Song.artist, func.count(Song.id).label("song_count")).where(
        Song.deleted_at.is_(None)
    )
    if search:
        query = query.where(Song.artist.ilike(f"%{search}%"))
    query = (
        query.group_by(Song.artist).order_by(func.count(Song.id).desc()).limit(limit)
    )
    result = await db.execute(query)
    return [{"artist": row[0], "song_count": row[1]} for row in result.all()]


@router.get("/{artist_name}/songs", response_model=list[SongOut])
async def get_artist_songs(
    artist_name: str,
    db: DbSession,
    sort: Annotated[str, Query()] = "title",
    order: Annotated[str, Query()] = "asc",
) -> Sequence[Song]:
    query = select(Song).where(
        Song.artist.ilike(artist_name), Song.deleted_at.is_(None)
    )
    sort_col = getattr(Song, sort, Song.title)
    if order == "desc":
        query = query.order_by(sort_col.desc())
    else:
        query = query.order_by(sort_col.asc())
    result = await db.execute(query)
    return result.scalars().all()
