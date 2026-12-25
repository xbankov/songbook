"""Write a new library epoch for offline sync.

Run as ``python -m app.sync_epoch`` after every database restore; the
restore endpoint calls it itself.

A restore moves the library and the sync sequence back in time, behind the
cursor every client holds, and brings back the epoch stored in the dump. A
new epoch makes those clients sync again from the start instead of silently
missing the changes that reuse the old sequence values.
"""

import asyncio
import logging
import uuid

from sqlalchemy import func, pool
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings
from app.models.sync import SyncState

logger = logging.getLogger(__name__)


async def rotate_epoch(url: str | None = None) -> uuid.UUID:
    """Store a new random epoch in `sync_state` and return it."""
    epoch = uuid.uuid4()
    statement = insert(SyncState).values(id=1, epoch=epoch, rotated_at=func.now())
    statement = statement.on_conflict_do_update(
        index_elements=[SyncState.id],
        set_={"epoch": epoch, "rotated_at": statement.excluded.rotated_at},
    )
    engine = create_async_engine(url or settings.database_url, poolclass=pool.NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(statement)
    finally:
        await engine.dispose()
    logger.info("Wrote a new sync epoch")
    return epoch


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(rotate_epoch())
