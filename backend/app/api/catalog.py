"""Lookups in the open song metadata catalog."""

from app.database import get_db
from app.models.catalog import CatalogSong
from app.schemas.catalog import CatalogSongOut
from app.services.catalog import MAX_TEXT, find_catalog_song
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("/match", response_model=CatalogSongOut)
async def match_catalog_song(
    title: str = Query(min_length=1, max_length=MAX_TEXT),
    artist: str | None = Query(default=None, max_length=MAX_TEXT),
    db: AsyncSession = Depends(get_db),
) -> CatalogSong:
    """The best known catalog song with this title (and artist, when given)."""
    song = await find_catalog_song(db, title, artist)
    if song is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No catalog song matches this title and artist. If the catalog "
            "is empty, import it with `python -m app.catalog import`.",
        )
    return song
