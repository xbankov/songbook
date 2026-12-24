"""Song export as ChordPro, text, ABC or LilyPond: one, selected or all songs."""

from app.database import get_db
from app.dependencies import load_song
from app.models.song import Song
from app.schemas.song import SongIdsRequest
from app.services.converters import (
    chordpro_to_abc,
    chordpro_to_ly,
    chordpro_to_text,
    ensure_chordpro_metadata,
    export_songs_as_chordpro,
    song_model_from_row,
    transpose_chordpro_body,
)
from app.services.http import content_disposition
from app.services.settings import get_or_create_settings as get_global_settings
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/songs", tags=["songs"])


@router.get("/export/bulk")
async def bulk_export(
    export_format: str = Query("chordpro", alias="format"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    result = await db.execute(
        select(Song).where(Song.deleted_at.is_(None)).order_by(Song.artist, Song.title)
    )
    songs = result.scalars().all()
    models = [song_model_from_row(s) for s in songs]

    if export_format == "text":
        content = "\n\n".join(chordpro_to_text(m) for m in models)
        media = "text/plain"
    elif export_format == "abc":
        content = "\n\n".join(chordpro_to_abc(m) for m in models)
        media = "text/plain"
    elif export_format == "lilypond":
        content = "\n\n".join(chordpro_to_ly(m) for m in models)
        media = "text/plain"
    else:
        # Keep the stored body (with {comment}, {tempo}, ...) like the other
        # ChordPro exports; only the metadata header comes from the fields.
        content = "\n\n---\n\n".join(
            ensure_chordpro_metadata(s.body, s.title, s.artist, s.capo, s.key)
            for s in songs
        )
        media = "text/plain"

    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": content_disposition(f"songs.{export_format}")},
    )


@router.post("/export/selected")
async def export_selected_songs(
    body: SongIdsRequest,
    export_format: str = Query("chordpro", alias="format"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    ids = list(dict.fromkeys(body.ids))
    result = await db.execute(
        select(Song).where(Song.id.in_(ids), Song.deleted_at.is_(None))
    )
    by_id = {str(song.id): song for song in result.scalars().all()}
    missing = [str(song_id) for song_id in ids if str(song_id) not in by_id]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Songs not found: {', '.join(missing)}",
        )
    selected = [by_id[str(song_id)] for song_id in ids]
    settings = await get_global_settings(db)

    if export_format == "chordpro":
        parts = []
        for song in selected:
            body = ensure_chordpro_metadata(
                song.body, song.title, song.artist, song.capo, song.key
            )
            parts.append(transpose_chordpro_body(body, settings.transpose))
        content = "\n\n---\n\n".join(parts)
        extension = "cho"
    else:
        models = []
        for song in selected:
            model = song_model_from_row(song)
            if settings.transpose:
                model = model.transpose(settings.transpose)
            models.append(model)
        if export_format == "text":
            content = "\n\n".join(chordpro_to_text(model) for model in models)
        elif export_format == "abc":
            content = "\n\n".join(chordpro_to_abc(model) for model in models)
        elif export_format == "lilypond":
            content = "\n\n".join(chordpro_to_ly(model) for model in models)
        else:
            content = export_songs_as_chordpro(models)
        extension = export_format

    return Response(
        content=content,
        media_type="text/plain",
        headers={"Content-Disposition": content_disposition(f"selected.{extension}")},
    )


@router.get("/{song_id}/export")
async def export_song_format(
    export_format: str = Query("chordpro", alias="format"),
    song: Song = Depends(load_song),
    db: AsyncSession = Depends(get_db),
) -> PlainTextResponse:
    settings = await get_global_settings(db)
    model = song_model_from_row(song)
    if settings.transpose:
        model = model.transpose(settings.transpose)

    if export_format == "text":
        content = chordpro_to_text(model)
    elif export_format == "abc":
        content = chordpro_to_abc(model)
    elif export_format == "lilypond":
        content = chordpro_to_ly(model)
    else:
        content = transpose_chordpro_body(
            ensure_chordpro_metadata(
                song.body, song.title, song.artist, song.capo, song.key
            ),
            settings.transpose,
        )

    return PlainTextResponse(
        content=content,
        headers={
            "Content-Disposition": content_disposition(f"{song.title}.{export_format}")
        },
    )
