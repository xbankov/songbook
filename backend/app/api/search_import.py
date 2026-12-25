import logging
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from app.services import ultimate_guitar
from app.services.scraper import SongImportError, import_from_url

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/search", tags=["search"])


@router.get("")
async def search_songs(
    q: Annotated[str, Query(min_length=2)],
    source: Annotated[str, Query()] = "all",
) -> dict[str, Any]:
    results = []
    if source in ("all", "ultimate-guitar"):
        try:
            results.extend(await run_in_threadpool(ultimate_guitar.search, q))
        except ultimate_guitar.UltimateGuitarError:
            logger.exception("Ultimate Guitar search failed")
    return {"results": results, "query": q}


@router.post("/import")
async def import_searched_song(url: Annotated[str, Query()]) -> dict[str, Any]:
    """Preview a song without saving it; same importer as POST /api/songs/import."""
    try:
        song = await run_in_threadpool(import_from_url, url)
    except SongImportError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {
        "title": song.title,
        "artist": song.artist,
        "capo": song.capo,
        "key": song.key,
        "body": str(song),
        "imported_from": url,
    }
