"""Song version history: list, restore, fork and favourite versions."""

import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.dependencies import DbSession, load_song, load_song_for_update
from app.models.song import Song, SongVersion
from app.schemas.song import SongOut, SongVersionOut

router = APIRouter(prefix="/api/songs", tags=["songs"])


@router.get("/{song_id}/versions", response_model=list[SongVersionOut])
async def list_versions(song_id: uuid.UUID, db: DbSession) -> Sequence[SongVersion]:
    result = await db.execute(
        select(SongVersion)
        .join(SongVersion.song)
        .where(SongVersion.song_id == song_id, Song.deleted_at.is_(None))
        .order_by(SongVersion.version.desc())
    )
    return result.scalars().all()


@router.get("/{song_id}/versions/{version_number}", response_model=SongVersionOut)
async def get_version(
    song_id: uuid.UUID, version_number: int, db: DbSession
) -> SongVersion:
    result = await db.execute(
        select(SongVersion)
        .join(SongVersion.song)
        .where(
            SongVersion.song_id == song_id,
            SongVersion.version == version_number,
            Song.deleted_at.is_(None),
        )
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Version not found"
        )
    return version


@router.post("/{song_id}/versions/{version_number}/restore", response_model=SongOut)
async def restore_version(
    song_id: uuid.UUID,
    version_number: int,
    song: Annotated[Song, Depends(load_song_for_update)],
    db: DbSession,
) -> Song:
    result = await db.execute(
        select(SongVersion).where(
            SongVersion.song_id == song_id, SongVersion.version == version_number
        )
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Version not found"
        )

    song.title = version.title
    song.artist = version.artist
    song.capo = version.capo
    song.key = version.key
    song.body = version.body
    song.version += 1

    restored = SongVersion(
        song_id=song.id,
        version=song.version,
        title=song.title,
        artist=song.artist,
        capo=song.capo,
        key=song.key,
        body=song.body,
    )
    db.add(restored)
    await db.flush()
    await db.refresh(song)
    return song


@router.post("/{song_id}/versions/{version_number}/favorite", response_model=SongOut)
async def favorite_version(
    song_id: uuid.UUID,
    version_number: int,
    song: Annotated[Song, Depends(load_song_for_update)],
    db: DbSession,
) -> Song:
    result = await db.execute(
        select(SongVersion).where(
            SongVersion.song_id == song_id, SongVersion.version == version_number
        )
    )
    if not result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Version not found"
        )
    meta = dict(song.metadata_ or {})
    favorites = set(meta.get("favorite_versions", []))
    favorites.add(version_number)
    meta["favorite_versions"] = sorted(favorites)
    song.metadata_ = meta
    await db.flush()
    await db.refresh(song)
    return song


@router.delete("/{song_id}/versions/{version_number}/favorite", response_model=SongOut)
async def unfavorite_version(
    version_number: int,
    song: Annotated[Song, Depends(load_song_for_update)],
    db: DbSession,
) -> Song:
    meta = dict(song.metadata_ or {})
    favorites = set(meta.get("favorite_versions", []))
    favorites.discard(version_number)
    meta["favorite_versions"] = sorted(favorites)
    song.metadata_ = meta
    await db.flush()
    await db.refresh(song)
    return song


@router.post(
    "/{song_id}/versions/{version_number}/fork",
    response_model=SongOut,
    status_code=status.HTTP_201_CREATED,
)
async def fork_version(
    song_id: uuid.UUID,
    version_number: int,
    song: Annotated[Song, Depends(load_song)],
    db: DbSession,
) -> Song:
    result = await db.execute(
        select(SongVersion).where(
            SongVersion.song_id == song_id, SongVersion.version == version_number
        )
    )
    version = result.scalar_one_or_none()
    if not version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Version not found"
        )

    forked = Song(
        title=f"{version.title} (fork)",
        artist=version.artist,
        capo=version.capo,
        key=version.key,
        body=version.body,
        metadata_={
            "forked_from": str(song.id),
            "forked_version": version_number,
        },
        version=1,
    )
    db.add(forked)
    await db.flush()
    db.add(
        SongVersion(
            song_id=forked.id,
            version=1,
            title=forked.title,
            artist=forked.artist,
            capo=forked.capo,
            key=forked.key,
            body=forked.body,
        )
    )
    await db.flush()
    await db.refresh(forked)
    return forked
