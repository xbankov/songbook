from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.api import (
    artists,
    auth,
    backup,
    catalog,
    chords,
    export,
    search_import,
    song_export,
    song_import,
    song_media,
    song_versions,
    songbook_cover,
    songbooks,
    songs,
    sync,
    tabs,
    tags,
)
from app.api.settings import router as settings_router
from app.config import settings
from app.database import init_db
from app.dependencies import require_auth
from app.schemas.sync import MAX_PUSH_BYTES, MAX_PUSH_LABEL
from app.services.auth import decode_token
from app.services.cover_image import MAX_COVER_IMAGE_BYTES, MAX_COVER_IMAGE_LABEL
from app.services.song_audio import MAX_AUDIO_BYTES, MAX_AUDIO_LABEL
from app.services.song_tabs import MAX_TAB_BYTES, MAX_TAB_LABEL
from app.services.tab_collection import (
    MAX_COLLECTION_UPLOAD_BYTES,
    MAX_COLLECTION_UPLOAD_LABEL,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await init_db()
    yield


app = FastAPI(
    title="Songbook API",
    description=(
        "Personal guitar chords songbook with versioning, import, and PDF export."
    ),
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


# Uploads checked before FastAPI parses the multipart body, keyed by the
# collection and last path segment of POST /api/<collection>/{id}/<segment>:
# (byte limit, limit label).
# "guitar-pro" is the collection import, POST /api/songs/import/guitar-pro.
UPLOAD_LIMITS = {
    ("songs", "tabs"): (MAX_TAB_BYTES, MAX_TAB_LABEL),
    ("songs", "audio"): (MAX_AUDIO_BYTES, MAX_AUDIO_LABEL),
    ("songs", "guitar-pro"): (
        MAX_COLLECTION_UPLOAD_BYTES,
        MAX_COLLECTION_UPLOAD_LABEL,
    ),
    ("songbooks", "cover-image"): (MAX_COVER_IMAGE_BYTES, MAX_COVER_IMAGE_LABEL),
}


def upload_is_too_large(content_length: str | None, max_bytes: int) -> bool:
    if content_length is None:
        return False
    if not content_length.isdigit():
        return True
    # Multipart boundaries add a little overhead beyond the file cap.
    return int(content_length) > max_bytes + 1024 * 1024


def has_access_token(request: Request) -> bool:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    payload = decode_token(token) if scheme.lower() == "bearer" and token else None
    return payload is not None and payload.get("type") == "access"


def not_authenticated() -> JSONResponse:
    return JSONResponse(
        {"detail": "Not authenticated"},
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


@app.middleware("http")
async def guard_uploads(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Reject large uploads before FastAPI parses/spools the multipart body."""
    limit = None
    if request.method == "POST":
        match request.url.path.split("/"):
            case [_, "api", resource, _, upload]:
                limit = UPLOAD_LIMITS.get((resource, upload))
    if limit is None:
        return await call_next(request)
    max_bytes, label = limit

    if not has_access_token(request):
        return not_authenticated()

    length = request.headers.get("content-length")
    if length is None:
        return JSONResponse(
            {"detail": "Content-Length is required for file uploads."},
            status_code=411,
        )
    if upload_is_too_large(length, max_bytes):
        return JSONResponse(
            {"detail": f"That file is too large. The limit is {label}."},
            status_code=413,
        )
    return await call_next(request)


@app.middleware("http")
async def guard_sync_push(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Reject an oversized sync push before its JSON is read and parsed."""
    if request.method != "POST" or request.url.path != "/api/sync/push":
        return await call_next(request)
    if not has_access_token(request):
        return not_authenticated()
    length = request.headers.get("content-length")
    if length is None:
        return JSONResponse(
            {"detail": "Content-Length is required for a sync push."},
            status_code=411,
        )
    if not length.isdigit() or int(length) > MAX_PUSH_BYTES:
        return JSONResponse(
            {
                "detail": f"A push is at most {MAX_PUSH_LABEL}. "
                "Send the outbox in smaller pushes."
            },
            status_code=413,
        )
    return await call_next(request)


# Add CORS after the guard so early 401/411/413 responses still get CORS
# headers for cross-origin browser clients.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count"],
)


# Public endpoints: /api/health, /api/auth/login, and the generated API docs
# (/api/docs, /api/openapi.json). Every other router below requires a token.
app.include_router(auth.router)
# The song routers share the /api/songs prefix. Fixed paths such as
# /api/songs/export/bulk are registered before the /{song_id} routes.
app.include_router(song_import.router, dependencies=[Depends(require_auth)])
app.include_router(song_export.router, dependencies=[Depends(require_auth)])
app.include_router(songs.router, dependencies=[Depends(require_auth)])
app.include_router(song_versions.router, dependencies=[Depends(require_auth)])
app.include_router(song_media.router, dependencies=[Depends(require_auth)])
app.include_router(tabs.router, dependencies=[Depends(require_auth)])
app.include_router(songbooks.router, dependencies=[Depends(require_auth)])
app.include_router(songbook_cover.router, dependencies=[Depends(require_auth)])
app.include_router(artists.router, dependencies=[Depends(require_auth)])
app.include_router(chords.router, dependencies=[Depends(require_auth)])
app.include_router(export.router, dependencies=[Depends(require_auth)])
app.include_router(search_import.router, dependencies=[Depends(require_auth)])
app.include_router(backup.router, dependencies=[Depends(require_auth)])
app.include_router(catalog.router, dependencies=[Depends(require_auth)])
app.include_router(settings_router, dependencies=[Depends(require_auth)])
app.include_router(tags.router, dependencies=[Depends(require_auth)])
app.include_router(sync.router, dependencies=[Depends(require_auth)])


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": settings.app_version}
