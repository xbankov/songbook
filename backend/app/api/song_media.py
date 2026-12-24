"""A song's audio recording, YouTube link and listening links."""

import logging
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.config import settings as app_settings
from app.dependencies import DbSession, load_song, load_song_for_update
from app.models.catalog import CatalogSong
from app.models.song import Song
from app.schemas.catalog import (
    SpotifyLinkChoice,
    SpotifyLookupOut,
    SpotifyTrackOut,
    YoutubeSuggestionsOut,
    YoutubeVideoChoice,
    YoutubeVideoOut,
)
from app.schemas.song import ListeningLinksUpdate, SongOut, YoutubeLinkUpdate
from app.services.catalog_links import Confidence
from app.services.listening_links import (
    InvalidListeningLinkError,
    keep_found_details,
    parse_listening_links,
)
from app.services.song_audio import (
    ALLOWED_AUDIO_LABEL,
    AUDIO_MEDIA_TYPES,
    MAX_AUDIO_BYTES,
    MAX_AUDIO_LABEL,
    AudioTooLargeError,
    audio_extension,
    save_capped,
    stored_audio_name,
    upload_path,
)
from app.services.spotify_links import (
    SpotifyLinkExistsError,
    attach_spotify_link,
    find_spotify_tracks,
    has_spotify_link,
)
from app.services.youtube import canonical_youtube_url
from app.services.youtube_links import (
    LINK_EXISTS,
    YoutubeLinkExistsError,
    attach_youtube_video,
    find_youtube_videos,
    has_youtube_link,
    set_manual_youtube_url,
    youtube_search_url,
)

router = APIRouter(prefix="/api/songs", tags=["songs"])
logger = logging.getLogger(__name__)


@router.post("/{song_id}/audio", status_code=status.HTTP_200_OK)
async def upload_audio(
    song_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    song: Annotated[Song, Depends(load_song_for_update)],
    db: DbSession,
) -> dict[str, Any]:
    # The song is locked so two uploads with different extensions cannot both
    # keep their file.
    ext = audio_extension(file.filename or "")
    if ext is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Choose an audio file ({ALLOWED_AUDIO_LABEL}).",
        )

    await run_in_threadpool(
        Path(app_settings.upload_dir).mkdir, parents=True, exist_ok=True
    )
    filename = f"{song_id}{ext}"
    filepath = upload_path(app_settings.upload_dir, filename)
    # Write to a temporary name first so a failed upload keeps the old file.
    partial = Path(
        upload_path(app_settings.upload_dir, f"{song_id}.{uuid.uuid4().hex}.part")
    )
    try:
        size = await run_in_threadpool(save_capped, file.file, partial, MAX_AUDIO_BYTES)
        if size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="The file is empty."
            )
        await run_in_threadpool(partial.replace, filepath)
    except AudioTooLargeError as e:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"That file is too large. The limit is {MAX_AUDIO_LABEL}.",
        ) from e
    finally:
        await run_in_threadpool(partial.unlink, missing_ok=True)

    meta = dict(song.metadata_) if song.metadata_ else {}
    previous = stored_audio_name(song_id, meta.get("audio_file"))
    meta["audio_file"] = filename
    song.metadata_ = meta
    # Commit before removing the old recording, so a failed commit cannot
    # leave the metadata pointing at a file that is already gone.
    await db.commit()
    if previous and previous != filename:
        previous_path = Path(upload_path(app_settings.upload_dir, previous))
        await run_in_threadpool(previous_path.unlink, missing_ok=True)
    return {"audio_file": filename, "size": size}


@router.get("/{song_id}/audio")
async def get_audio(
    song_id: uuid.UUID,
    song: Annotated[Song, Depends(load_song)],
) -> FileResponse:
    meta = song.metadata_ or {}
    if not meta.get("audio_file"):
        raise HTTPException(status_code=404, detail="No audio file")
    audio_file = stored_audio_name(song_id, meta["audio_file"])
    if audio_file is None:
        logger.warning("Song %s has an invalid audio file name", song_id)
        raise HTTPException(status_code=404, detail="Audio file not found")
    filepath = upload_path(app_settings.upload_dir, audio_file)
    if not await run_in_threadpool(Path(filepath).exists):
        raise HTTPException(status_code=404, detail="Audio file not found")
    # Files saved before the format check may have any extension. They are
    # still served, but as plain bytes so a browser never renders them.
    media_type = AUDIO_MEDIA_TYPES.get(
        Path(audio_file).suffix.lower(), "application/octet-stream"
    )
    return FileResponse(
        filepath,
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete("/{song_id}/audio", status_code=status.HTTP_200_OK)
async def delete_audio(
    song_id: uuid.UUID,
    song: Annotated[Song, Depends(load_song)],
    db: DbSession,
) -> dict[str, str]:
    meta = dict(song.metadata_) if song.metadata_ else {}
    audio_file = stored_audio_name(song_id, meta.pop("audio_file", None))
    song.metadata_ = meta
    if audio_file:
        filepath = Path(upload_path(app_settings.upload_dir, audio_file))
        await run_in_threadpool(filepath.unlink, missing_ok=True)
    await db.flush()
    return {"status": "ok"}


@router.put("/{song_id}/youtube", response_model=SongOut)
async def set_youtube_link(
    body: YoutubeLinkUpdate,
    song: Annotated[Song, Depends(load_song)],
    db: DbSession,
) -> Song:
    """Set or clear the song's YouTube link (#25).

    The link lives in song metadata, so it does not create a new version.
    """
    url = None
    if body.url and body.url.strip():
        url = canonical_youtube_url(body.url)
        if url is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Not a YouTube video link",
            )
    meta = dict(song.metadata_ or {})
    set_manual_youtube_url(meta, url)
    song.metadata_ = meta
    await db.flush()
    await db.refresh(song)
    return song


def _attach_video(song: Song, video: CatalogSong, confidence: Confidence) -> None:
    try:
        attach_youtube_video(song, video, confidence)
    except YoutubeLinkExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/{song_id}/youtube/suggest")
async def suggest_youtube_video(
    song: Song = Depends(load_song_for_update),
    db: AsyncSession = Depends(get_db),
) -> YoutubeSuggestionsOut:
    """Look up the song's YouTube video in the local catalog.

    A certain match is attached at once; otherwise up to three videos are
    returned for the user to choose from, and nothing is saved. The lookup
    reads only the local catalog, never a third-party service.
    """
    if has_youtube_link(song.metadata_):
        raise HTTPException(status.HTTP_409_CONFLICT, LINK_EXISTS)
    lookup = await find_youtube_videos(db, song.title, song.artist)
    if lookup.match is not None:
        _attach_video(song, lookup.match, "high")
        await db.flush()
        await db.refresh(song)
    return YoutubeSuggestionsOut(
        song=SongOut.model_validate(song),
        found=YoutubeVideoOut.model_validate(lookup.match) if lookup.match else None,
        candidates=[YoutubeVideoOut.model_validate(c) for c in lookup.candidates],
        search_url=youtube_search_url(song.title, song.artist),
    )


@router.put("/{song_id}/youtube/choice", response_model=SongOut)
async def choose_youtube_video(
    body: YoutubeVideoChoice,
    song: Song = Depends(load_song_for_update),
    db: AsyncSession = Depends(get_db),
) -> Song:
    """Attach the catalog video the user picked from a lookup's candidates."""
    video = await db.get(CatalogSong, body.wikidata_id)
    if video is None or not video.youtube_video_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "The catalog no longer has this YouTube video. Look up the video again.",
        )
    _attach_video(song, video, "chosen")
    await db.flush()
    await db.refresh(song)
    return song


@router.put("/{song_id}/listening-links", response_model=SongOut)
async def set_listening_links(
    body: ListeningLinksUpdate,
    song: Annotated[Song, Depends(load_song_for_update)],
    db: DbSession,
) -> Song:
    """Replace the song's streaming links (Spotify, Apple Music and others).

    The links live in song metadata, so they do not create a new version.
    """
    try:
        links = parse_listening_links(body.links)
    except InvalidListeningLinkError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    meta = dict(song.metadata_ or {})
    if links:
        meta["listening_links"] = keep_found_details(links, meta.get("listening_links"))
    else:
        meta.pop("listening_links", None)
    song.metadata_ = meta
    await db.flush()
    await db.refresh(song)
    return song


def _attach(song: Song, track: CatalogSong, confidence: Confidence) -> None:
    try:
        attach_spotify_link(song, track, confidence)
    except SpotifyLinkExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except InvalidListeningLinkError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.post("/{song_id}/spotify-link/find")
async def find_spotify_link(
    song: Annotated[Song, Depends(load_song_for_update)],
    db: DbSession,
) -> SpotifyLookupOut:
    """Look up the song's Spotify track in the local catalog.

    A certain match is attached at once; otherwise up to three tracks are
    returned for the user to choose from, and nothing is saved. The lookup
    reads only the local catalog, never a third-party service.
    """
    if has_spotify_link(song.metadata_):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This song has a Spotify link already. Remove it to look up another.",
        )
    lookup = await find_spotify_tracks(db, song.title, song.artist)
    if lookup.match is not None:
        _attach(song, lookup.match, "high")
        await db.flush()
        await db.refresh(song)
    return SpotifyLookupOut(
        song=SongOut.model_validate(song),
        found=SpotifyTrackOut.model_validate(lookup.match) if lookup.match else None,
        candidates=[SpotifyTrackOut.model_validate(c) for c in lookup.candidates],
    )


@router.put("/{song_id}/spotify-link", response_model=SongOut)
async def choose_spotify_link(
    body: SpotifyLinkChoice,
    song: Annotated[Song, Depends(load_song_for_update)],
    db: DbSession,
) -> Song:
    """Attach the catalog track the user picked from a lookup's candidates."""
    track = await db.get(CatalogSong, body.wikidata_id)
    if track is None or not track.spotify_track_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "The catalog no longer has this Spotify track. Look up the link again.",
        )
    _attach(song, track, "chosen")
    await db.flush()
    await db.refresh(song)
    return song
