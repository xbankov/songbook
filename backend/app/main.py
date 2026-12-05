from contextlib import asynccontextmanager

from app.api import artists, auth, backup, chords, export, search_import
from app.api import settings as settings_router
from app.api import songbooks, songs, tabs, tags
from app.config import settings
from app.database import init_db
from app.dependencies import require_auth
from app.services.auth import decode_token
from app.services.song_tabs import MAX_TAB_BYTES
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="Songbook API",
    description="Personal guitar chords songbook with versioning, import, and PDF export.",
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


def tab_upload_is_too_large(content_length: str | None) -> bool:
    if content_length is None:
        return False
    if not content_length.isdigit():
        return True
    # Multipart boundaries add a little overhead beyond the 10 MB file cap.
    return int(content_length) > MAX_TAB_BYTES + 1024 * 1024


@app.middleware("http")
async def guard_tab_upload(request: Request, call_next):
    """Reject tab uploads before FastAPI parses/spools the multipart body."""
    parts = request.url.path.split("/")
    is_tab_upload = (
        request.method == "POST"
        and len(parts) == 5
        and parts[1:3] == ["api", "songs"]
        and parts[4] == "tabs"
    )
    if not is_tab_upload:
        return await call_next(request)

    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    payload = decode_token(token) if scheme.lower() == "bearer" and token else None
    if payload is None or payload.get("type") != "access":
        return JSONResponse(
            {"detail": "Not authenticated"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    length = request.headers.get("content-length")
    if length is None:
        return JSONResponse(
            {"detail": "Content-Length is required for tab uploads."},
            status_code=411,
        )
    if tab_upload_is_too_large(length):
        return JSONResponse(
            {"detail": "That file is too large. The limit is 10 MB."},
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
app.include_router(songs.router, dependencies=[Depends(require_auth)])
app.include_router(tabs.router, dependencies=[Depends(require_auth)])
app.include_router(songbooks.router, dependencies=[Depends(require_auth)])
app.include_router(artists.router, dependencies=[Depends(require_auth)])
app.include_router(chords.router, dependencies=[Depends(require_auth)])
app.include_router(export.router, dependencies=[Depends(require_auth)])
app.include_router(search_import.router, dependencies=[Depends(require_auth)])
app.include_router(backup.router, dependencies=[Depends(require_auth)])
app.include_router(settings_router.router, dependencies=[Depends(require_auth)])
app.include_router(tags.router, dependencies=[Depends(require_auth)])


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": settings.app_version}
