"""Records and responses of the offline sync API (docs/sync-protocol.md)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.song import SongOut
from app.schemas.songbook import (
    SongbookMetadata,
    SongbookOut,
    SongbookPrintSettings,
)

# The largest value of the BigInteger seq column.
MAX_SEQ = 2**63 - 1
# A client with a longer outbox sends it in several pushes.
MAX_PUSH_MUTATIONS = 100
MAX_PUSH_BYTES = 2 * 1024 * 1024
MAX_PUSH_LABEL = "2 MiB"
# Within the Integer columns, so a bad value is rejected instead of failing
# in the database.
INT32_MIN, INT32_MAX = -(2**31), 2**31 - 1


def _has_nul(value: object) -> bool:
    """Whether a string anywhere in a JSON value holds a NUL character."""
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_has_nul(key) or _has_nul(item) for key, item in value.items())
    if isinstance(value, list):
        return any(_has_nul(item) for item in value)
    return False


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
    # "entries" reads back a copy stored as JSON with a push result.
    entries: list[SyncSongbookEntry] = Field(
        validation_alias=AliasChoices("visible_entries", "entries")
    )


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


class SyncSongData(BaseModel):
    """The fields of a song that a client sets on push.

    Server-owned fields (`id`, `version`, `created_at`, `updated_at`) are
    refused instead of ignored, so a client that sends a pulled record back
    unchanged learns about it at once.
    """

    title: str = Field(min_length=1, max_length=512)
    artist: str = Field(min_length=1, max_length=512)
    capo: int = Field(0, ge=INT32_MIN, le=INT32_MAX)
    key: str | None = Field(None, max_length=16)
    body: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    tags: list[Annotated[str, StringConstraints(max_length=128)]] = Field(
        default_factory=list
    )

    model_config = {"extra": "forbid"}

    @field_validator("title", "artist")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "must not be blank"
            raise ValueError(msg)
        return value

    # Postgres text and JSONB refuse NUL, so without this check the write
    # fails the whole push instead of rejecting this one mutation.
    @field_validator("title", "artist", "key", "body", "metadata", "tags")
    @classmethod
    def _no_nul(cls, value: object) -> object:
        if _has_nul(value):
            msg = "must not contain a NUL character"
            raise ValueError(msg)
        return value


class SyncSongbookEntryData(BaseModel):
    """One entry of a pushed songbook, with the REST API's limits."""

    id: UUID
    song_id: UUID
    transpose: int = Field(0, ge=-11, le=11)
    # Stored as 0 or 1: one or two columns.
    double_column: int = Field(0, ge=0, le=1)
    # Null follows the song's own capo.
    capo: int | None = Field(None, ge=0, le=11)

    model_config = {"extra": "forbid"}


class SyncSongbookData(SongbookMetadata):
    """The fields of a songbook that a client sets on push.

    Server-owned fields (`id`, `has_cover_image`, `created_at`,
    `updated_at`) are refused, as for songs. The cover image itself is not
    synced in v1.
    """

    name: str = Field(min_length=1, max_length=512)
    description: str | None = ""
    chord_diagrams: Literal["none", "uncommon", "all"] = "none"
    print_settings: SongbookPrintSettings | None = None
    entries: list[SyncSongbookEntryData] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")

    @field_validator("name")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "must not be blank"
            raise ValueError(msg)
        return value

    # Postgres text refuses NUL; see SyncSongData.
    @field_validator("name", "description", "subtitle", "author", "genre", "difficulty")
    @classmethod
    def _no_nul(cls, value: object) -> object:
        if _has_nul(value):
            msg = "must not contain a NUL character"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _unique_entry_ids(self) -> "SyncSongbookData":
        ids = [entry.id for entry in self.entries]
        if len(ids) != len(set(ids)):
            msg = "entries must not repeat an entry id"
            raise ValueError(msg)
        return self


class SyncMutationIn(BaseModel):
    """One change from a client's outbox.

    `data` is checked per mutation when it is applied, so one bad record is
    rejected on its own instead of failing the whole push.
    """

    mutation_id: UUID
    type: Literal["song", "songbook"]
    op: Literal["create", "update", "delete"]
    id: UUID
    base_seq: int | None = Field(None, ge=0, le=MAX_SEQ)
    data: dict[str, Any] | None = None


class SyncPushIn(BaseModel):
    cursor: str | None = None
    # The count limit answers 413, so the route checks it, not the schema.
    mutations: list[SyncMutationIn]


class SyncOverwritten(BaseModel):
    """The server's copy of a record just before a stale push replaced it."""

    deleted: bool
    data: SongOut | SyncSongbook | None


class SyncMutationResult(BaseModel):
    mutation_id: UUID
    status: Literal["applied", "rejected"]
    # The record's seq after the mutation; None when no record exists.
    seq: int | None = None
    replayed: bool = False
    overwritten: SyncOverwritten | None = None
    error: SyncErrorOut | None = None


class SyncPushOut(BaseModel):
    results: list[SyncMutationResult]
