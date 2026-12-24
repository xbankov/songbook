from collections.abc import Iterable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

MAX_TAG_LENGTH = 128  # the length of the tag name column


class TagOut(BaseModel):
    id: UUID
    name: str


class TagCountOut(BaseModel):
    name: str
    count: int


class SongCreate(BaseModel):
    title: str
    artist: str = "Unknown"
    capo: int = 0
    key: str | None = None
    body: str = ""
    tags: list[str] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict, alias="metadata_")

    @field_validator("tags")
    @classmethod
    def _tags_fit_column(cls, value: list[str]) -> list[str]:
        for tag in value:
            if len(tag) > MAX_TAG_LENGTH:
                msg = f"Tag names must be {MAX_TAG_LENGTH} characters or fewer"
                raise ValueError(msg)
        return value


class SongUpdate(BaseModel):
    title: str | None = None
    artist: str | None = None
    capo: int | None = None
    key: str | None = None
    body: str | None = None
    tags: list[str] | None = None
    metadata: dict | None = Field(default=None, alias="metadata_")

    @field_validator("tags")
    @classmethod
    def _tags_fit_column(cls, value: list[str] | None) -> list[str] | None:
        for tag in value or []:
            if len(tag) > MAX_TAG_LENGTH:
                msg = f"Tag names must be {MAX_TAG_LENGTH} characters or fewer"
                raise ValueError(msg)
        return value


class SongOut(BaseModel):
    id: UUID
    title: str
    artist: str
    capo: int
    key: str | None
    body: str
    # Read from the ORM attribute `metadata_`, but serialise as `metadata`,
    # the key the frontend reads (an output alias would emit `metadata_`).
    metadata: dict = Field(validation_alias="metadata_")
    version: int
    created_at: datetime
    updated_at: datetime
    tags: list[str] = Field(default_factory=list)

    @field_validator("tags", mode="before")
    @classmethod
    def _tag_names(cls, value: Iterable[object] | None) -> list[str]:
        if value is None:
            return []
        return [getattr(tag, "name", tag) for tag in value]

    model_config = {"from_attributes": True, "populate_by_name": True}


class YoutubeLinkUpdate(BaseModel):
    # None or "" removes the link.
    url: str | None = Field(None, max_length=2048)


class ListeningLinksUpdate(BaseModel):
    # The full list replaces the stored one; an empty list removes all links.
    # The count limit is checked after blanks and duplicates are dropped.
    links: list[Annotated[str, StringConstraints(max_length=2048)]] = Field(
        default_factory=list, max_length=50
    )


class SongIdsRequest(BaseModel):
    ids: list[UUID]


class SongVersionOut(BaseModel):
    id: UUID
    song_id: UUID
    version: int
    title: str
    artist: str
    capo: int
    key: str | None
    body: str
    author: str
    created_at: datetime

    model_config = {"from_attributes": True}


class SongWithVersions(BaseModel):
    song: SongOut
    versions: list[SongVersionOut]


class SongTabOut(BaseModel):
    id: UUID
    song_id: UUID
    filename: str
    format: str
    size: int
    is_default: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class SongTabDefaultUpdate(BaseModel):
    is_default: bool


class SongSourceOut(BaseModel):
    id: UUID
    song_id: UUID
    source_type: str
    source_url: str | None
    fetched_at: datetime
    parser_version: str | None

    model_config = {"from_attributes": True}
