"""Records and responses of the offline sync API (docs/sync-protocol.md)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from app.schemas.song import SongOut
from app.schemas.songbook import SongbookOut
from pydantic import BaseModel, Field


class SyncSongbookEntry(BaseModel):
    """One songbook entry; its place in the list is its order."""

    id: UUID
    song_id: UUID
    transpose: int
    double_column: int
    capo: int | None = None

    model_config = {"from_attributes": True}


class SyncSongbook(SongbookOut):
    chord_diagrams: str
    # Entries of deleted songs stay stored on the server but are not sent.
    entries: list[SyncSongbookEntry] = Field(validation_alias="visible_entries")


class SyncUpsert(BaseModel):
    type: Literal["song", "songbook"]
    id: UUID
    op: Literal["upsert"] = "upsert"
    seq: int
    data: SongOut | SyncSongbook


class SyncDelete(BaseModel):
    type: Literal["song", "songbook"]
    id: UUID
    op: Literal["delete"] = "delete"
    seq: int
    deleted_at: datetime


SyncChangeOut = Annotated[SyncUpsert | SyncDelete, Field(discriminator="op")]


class SyncPullOut(BaseModel):
    cursor: str
    has_more: bool
    changes: list[SyncChangeOut]


class SyncErrorOut(BaseModel):
    detail: str
    code: str
