import io
import uuid
from collections.abc import Callable
from functools import partial

from app.database import get_db
from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry
from app.schemas.song import SongIdsRequest
from app.schemas.songbook import SongbookPrintSettings
from app.services.converters import (
    ensure_chordpro_metadata,
    song_model_from_row,
    transpose_chordpro_body,
)
from app.services.cover_image import cover_image_data_uri
from app.services.http import content_disposition
from app.services.pdf import (
    PdfRenderingUnavailableError,
    SongbookCover,
    generate_song_pdf,
    generate_songbook_pdf,
)
from app.services.settings import get_or_create_settings as get_global_settings
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, undefer

router = APIRouter(prefix="/api/export", tags=["export"])


def _render_songbook_pdf(render: Callable[[], io.BytesIO]) -> bytes:
    """Render a songbook PDF, or answer 503 when the server cannot render one."""
    try:
        return render().getvalue()
    except PdfRenderingUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/song/{song_id}/pdf")
async def export_song_pdf(
    song_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Response:
    result = await db.execute(
        select(Song).where(Song.id == song_id, Song.deleted_at.is_(None))
    )
    song = result.scalar_one_or_none()
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")
    settings = await get_global_settings(db)
    song_model = song_model_from_row(song)
    pdf = generate_song_pdf(song_model, settings=settings)
    return Response(
        content=pdf.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": content_disposition(f"{song.title}.pdf", inline=True)
        },
    )


@router.post("/selected/pdf")
async def export_selected_pdf(
    body: SongIdsRequest,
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
            status_code=404, detail=f"Songs not found: {', '.join(missing)}"
        )
    selected = [by_id[str(song_id)] for song_id in ids]
    settings = await get_global_settings(db)
    songs = [song_model_from_row(song) for song in selected]
    per_song = [
        {"transpose": 0, "double_column": bool(settings.double_column)} for _ in songs
    ]
    pdf = _render_songbook_pdf(
        partial(
            generate_songbook_pdf,
            songs,
            settings,
            SongbookCover(title="Selected songs"),
            per_song=per_song,
        )
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": content_disposition("selected.pdf", inline=True)
        },
    )


def songbook_metadata(songbook: Songbook) -> list[tuple[str, str]]:
    """(label, value) pairs for the songbook PDF cover, skipping blanks."""
    fields = [
        ("Author", songbook.author),
        ("Date", songbook.date.isoformat() if songbook.date else None),
        ("Genre", songbook.genre),
        ("Difficulty", songbook.difficulty),
    ]
    return [(label, value) for label, value in fields if value]


def _songbook_cover(songbook: Songbook) -> SongbookCover:
    return SongbookCover(
        title=songbook.name,
        subtitle=songbook.subtitle,
        description=songbook.description or "",
        metadata=songbook_metadata(songbook),
        image=(
            cover_image_data_uri(songbook.cover_image, songbook.cover_image_type)
            if songbook.has_cover_image
            else None
        ),
    )


@router.get("/songbook/{songbook_id}/pdf")
async def export_songbook_pdf(
    songbook_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Response:
    result = await db.execute(
        select(Songbook)
        .where(Songbook.id == songbook_id, Songbook.deleted_at.is_(None))
        .options(
            selectinload(Songbook.entries).selectinload(SongbookEntry.song),
            undefer(Songbook.cover_image),
        )
    )
    songbook = result.scalar_one_or_none()
    if not songbook:
        raise HTTPException(status_code=404, detail="Songbook not found")
    settings = await get_global_settings(db)
    songs = []
    per_song = []
    for entry in songbook.visible_entries:
        song_model = song_model_from_row(entry.song)
        songs.append(song_model)
        per_song.append(
            {
                "transpose": entry.transpose,
                # Each entry owns its column layout, matching the screen view;
                # the global setting only applies to single/selected PDFs.
                "double_column": bool(entry.double_column),
                # None keeps the song's own capo and chord shapes.
                "capo": entry.capo,
            }
        )
    # A large cover image takes seconds to render. In a worker thread it does
    # not hold up other requests.
    pdf = await run_in_threadpool(
        _render_songbook_pdf,
        partial(
            generate_songbook_pdf,
            songs,
            settings,
            _songbook_cover(songbook),
            per_song=per_song,
            print_settings=SongbookPrintSettings.model_validate(
                songbook.print_settings or {}
            ),
        ),
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": content_disposition(
                f"{songbook.name}.pdf", inline=True
            )
        },
    )


@router.get("/songbook/{songbook_id}/chordpro")
async def export_songbook_chordpro(
    songbook_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> Response:
    result = await db.execute(
        select(Songbook)
        .where(Songbook.id == songbook_id, Songbook.deleted_at.is_(None))
        .options(selectinload(Songbook.entries).selectinload(SongbookEntry.song))
    )
    songbook = result.scalar_one_or_none()
    if not songbook:
        raise HTTPException(status_code=404, detail="Songbook not found")
    settings = await get_global_settings(db)
    songs = []
    for entry in songbook.visible_entries:
        if entry.song is None:
            continue
        body = ensure_chordpro_metadata(
            entry.song.body,
            entry.song.title,
            entry.song.artist,
            entry.song.capo,
            entry.song.key,
        )
        songs.append(
            transpose_chordpro_body(body, settings.transpose + entry.transpose)
        )
    content = "\n\n---\n\n".join(songs)
    return Response(
        content=content,
        media_type="text/plain",
        headers={"Content-Disposition": content_disposition(f"{songbook.name}.cho")},
    )
