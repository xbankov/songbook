"""A songbook's cover image."""

import uuid
from datetime import UTC, datetime

from app.database import get_db
from app.models.songbook import Songbook
from app.schemas.songbook import SongbookOut
from app.services.cover_image import (
    MAX_COVER_IMAGE_BYTES,
    MAX_COVER_IMAGE_LABEL,
    InvalidCoverImageError,
    cover_image_media_type,
)
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

router = APIRouter(prefix="/api/songbooks/{songbook_id}/cover-image", tags=["covers"])


async def _load_songbook(
    db: AsyncSession, songbook_id: uuid.UUID, *, with_image: bool = False
) -> Songbook:
    query = select(Songbook).where(
        Songbook.id == songbook_id, Songbook.deleted_at.is_(None)
    )
    if with_image:
        query = query.options(undefer(Songbook.cover_image))
    songbook = (await db.execute(query)).scalar_one_or_none()
    if songbook is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Songbook not found"
        )
    return songbook


async def _store(
    db: AsyncSession, songbook: Songbook, content: bytes | None, media_type: str | None
) -> Songbook:
    songbook.cover_image = content
    songbook.cover_image_type = media_type
    songbook.updated_at = datetime.now(UTC)
    await db.flush()
    return songbook


@router.post("", response_model=SongbookOut)
async def upload_cover_image(
    songbook_id: uuid.UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> Songbook:
    """Set the songbook's cover image, replacing the one it had."""
    songbook = await _load_songbook(db, songbook_id)
    content = await file.read(MAX_COVER_IMAGE_BYTES + 1)
    if len(content) > MAX_COVER_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"That file is too large. The limit is {MAX_COVER_IMAGE_LABEL}.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The file is empty."
        )
    try:
        # Decoding is CPU work; keep it off the event loop.
        media_type = await run_in_threadpool(cover_image_media_type, content)
    except InvalidCoverImageError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)
        ) from error
    return await _store(db, songbook, content, media_type)


@router.get("")
async def get_cover_image(
    songbook_id: uuid.UUID, db: AsyncSession = Depends(get_db)
) -> Response:
    songbook = await _load_songbook(db, songbook_id, with_image=True)
    if not songbook.has_cover_image:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This songbook has no cover image",
        )
    return Response(
        content=songbook.cover_image,
        media_type=songbook.cover_image_type,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete("", response_model=SongbookOut)
async def delete_cover_image(
    songbook_id: uuid.UUID, db: AsyncSession = Depends(get_db)
) -> Songbook:
    songbook = await _load_songbook(db, songbook_id)
    if not songbook.has_cover_image:
        # A repeated delete has nothing to change.
        return songbook
    return await _store(db, songbook, None, None)
