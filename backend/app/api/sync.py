"""Offline sync for the mobile app (docs/sync-protocol.md)."""

import logging

from app.database import get_db
from app.schemas.sync import (
    MAX_PUSH_MUTATIONS,
    SyncErrorOut,
    SyncPullOut,
    SyncPushIn,
    SyncPushOut,
)
from app.services.sync_pull import CursorReset, pull_changes
from app.services.sync_push import push_changes
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sync", tags=["sync"])


def cursor_reset_response() -> JSONResponse:
    # The detail is fixed so no exception text reaches the client; the
    # reason for the reset goes to the log instead.
    return JSONResponse(
        status_code=status.HTTP_410_GONE,
        content={
            "detail": "Cursor is no longer valid. Drop the cursor and sync again from the start.",
            "code": "cursor_reset",
        },
    )


@router.get(
    "/changes",
    response_model=SyncPullOut,
    responses={status.HTTP_410_GONE: {"model": SyncErrorOut}},
)
async def get_changes(
    since: str | None = Query(
        None, description="The cursor from the last pull; leave out for a full sync"
    ),
    limit: int = Query(500, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await pull_changes(db, since, limit)
    except CursorReset as error:
        logger.info("Sync cursor reset: %s", error)
        return cursor_reset_response()


@router.post(
    "/push",
    response_model=SyncPushOut,
    responses={
        status.HTTP_410_GONE: {"model": SyncErrorOut},
        status.HTTP_413_CONTENT_TOO_LARGE: {},
        status.HTTP_501_NOT_IMPLEMENTED: {},
    },
)
async def push(body: SyncPushIn, db: AsyncSession = Depends(get_db)):
    """Apply the client's outbox; see docs/sync-protocol.md, "Push"."""
    if len(body.mutations) > MAX_PUSH_MUTATIONS:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"A push holds at most {MAX_PUSH_MUTATIONS} mutations. "
            "Send the rest in another push.",
        )
    if any(mutation.type == "songbook" for mutation in body.mutations):
        # A rejected result would make the client drop the change from its
        # outbox. A 5xx applies nothing, so the client keeps it and retries.
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="This server cannot apply songbook changes yet. "
            "Keep them in the outbox and push again after a server update.",
        )
    try:
        return await push_changes(db, body)
    except CursorReset as error:
        logger.info("Sync cursor reset on push: %s", error)
        return cursor_reset_response()
