"""Offline sync for the mobile app (docs/sync-protocol.md)."""

import logging

from app.database import get_db
from app.schemas.sync import SyncErrorOut, SyncPullOut
from app.services.sync_pull import CursorReset, pull_changes
from fastapi import APIRouter, Depends, Query, status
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
