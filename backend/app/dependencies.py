import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.song import Song
from app.services.auth import decode_token

security = HTTPBearer(auto_error=False)

# One session per request; it commits when the request succeeds.
DbSession = Annotated[AsyncSession, Depends(get_db)]


async def require_auth(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> None:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token(credentials.credentials)
    if payload is None or payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def _load_song(db: AsyncSession, song_id: uuid.UUID, *, lock: bool) -> Song:
    query = select(Song).where(Song.id == song_id, Song.deleted_at.is_(None))
    if lock:
        query = query.with_for_update()
    result = await db.execute(query)
    song = result.scalar_one_or_none()
    if song is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Song not found"
        )
    return song


async def load_song(song_id: uuid.UUID, db: DbSession) -> Song:
    """The song named in the path, or 404."""
    return await _load_song(db, song_id, lock=False)


async def load_song_for_update(song_id: uuid.UUID, db: DbSession) -> Song:
    """The song named in the path, locked until the request's transaction ends.

    Handlers that change the song or its files use this, so concurrent
    requests for the same song run one after another.
    """
    return await _load_song(db, song_id, lock=True)
