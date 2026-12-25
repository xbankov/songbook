"""Offline sync for the mobile app (docs/sync-protocol.md)."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse

from app.dependencies import DbSession
from app.schemas.sync import (
    MAX_PUSH_MUTATIONS,
    SyncErrorOut,
    SyncPullOut,
    SyncPushIn,
    SyncPushOut,
)
from app.services.sync_pull import CursorResetError, pull_changes
from app.services.sync_push import push_changes

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/sync", tags=["sync"])


def cursor_reset_response() -> JSONResponse:
    # The detail is fixed so no exception text reaches the client; the
    # reason for the reset goes to the log instead.
    return JSONResponse(
        status_code=status.HTTP_410_GONE,
        content={
            "detail": "Cursor is no longer valid. "
            "Drop the cursor and sync again from the start.",
            "code": "cursor_reset",
        },
    )


@router.get(
    "/changes",
    response_model=SyncPullOut,
    responses={status.HTTP_410_GONE: {"model": SyncErrorOut}},
)
async def get_changes(
    db: DbSession,
    since: Annotated[
        str | None,
        Query(description="The cursor from the last pull; leave out for a full sync"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> SyncPullOut | JSONResponse:
    try:
        return await pull_changes(db, since, limit)
    except CursorResetError as error:
        logger.info("Sync cursor reset: %s", error)
        return cursor_reset_response()


@router.post(
    "/push",
    response_model=SyncPushOut,
    responses={
        status.HTTP_410_GONE: {"model": SyncErrorOut},
        status.HTTP_413_CONTENT_TOO_LARGE: {},
    },
)
async def push(body: SyncPushIn, db: DbSession) -> SyncPushOut | JSONResponse:
    """Apply the client's outbox; see docs/sync-protocol.md, "Push"."""
    if len(body.mutations) > MAX_PUSH_MUTATIONS:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"A push holds at most {MAX_PUSH_MUTATIONS} mutations. "
            "Send the rest in another push.",
        )
    try:
        return await push_changes(db, body)
    except CursorResetError as error:
        logger.info("Sync cursor reset on push: %s", error)
        return cursor_reset_response()
