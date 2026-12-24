from datetime import date as Date
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.schemas.song import SongOut
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SongbookMetadata(BaseModel):
    subtitle: str | None = Field(None, max_length=512)
    author: str | None = Field(None, max_length=256)
    date: Date | None = None
    genre: str | None = Field(None, max_length=128)
    difficulty: str | None = Field(None, max_length=64)

    @field_validator("subtitle", "author", "genre", "difficulty")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class SongbookPrintSettings(BaseModel):
    """A songbook's own print layout; a null value follows the global settings.

    The values end up in the PDF stylesheet, so each one is limited to a fixed
    set or a strict pattern.
    """

    model_config = ConfigDict(extra="forbid")

    paper_size: Literal["A4", "A5", "Letter"] | None = None
    orientation: Literal["portrait", "landscape"] | None = None
    margin_mm: int | None = Field(None, ge=5, le=40)
    font_size: int | None = Field(None, ge=6, le=24)
    chord_weight: Literal["normal", "bold"] | None = None
    chord_color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    page_numbers: bool | None = None
    # The first page: title, description and the songbook metadata.
    cover_page: bool | None = None
    table_of_contents: bool | None = None
    # "keep_together" lets songs share a page but moves a song that would be
    # split onto the next page.
    page_breaks: Literal["new_page", "keep_together"] | None = None
    section_labels: Literal["underlined", "plain", "hidden"] | None = None
    # Each entry stores its own column layout, so this is only the layout a
    # song starts with when it is added to the songbook.
    default_columns: Literal[1, 2] | None = None
    # Prints the A5 pages two to a landscape A4 sheet, in the order that
    # gives a booklet when the sheets are printed on both sides and folded.
    booklet: bool | None = None
    # Starts every song longer than one page on a left page, so a two-page
    # song lies open on one spread. A blank page is added before it when
    # needed. Off unless set.
    long_songs_start_left: bool | None = None

    @model_validator(mode="after")
    def _booklet_needs_a5_portrait(self) -> "SongbookPrintSettings":
        if self.booklet and (
            self.paper_size != "A5" or self.orientation == "landscape"
        ):
            msg = "Booklet printing needs A5 paper in portrait orientation"
            raise ValueError(msg)
        return self


class SongbookPrintPreset(BaseModel):
    """A named set of print settings to start a songbook's layout from."""

    id: str
    name: str
    settings: SongbookPrintSettings


class SongbookCreate(SongbookMetadata):
    name: str
    description: str = ""


class SongbookUpdate(SongbookMetadata):
    name: str | None = None
    description: str | None = None
    # Replaces the stored settings; null clears them all.
    print_settings: SongbookPrintSettings | None = None


class SongbookOut(BaseModel):
    id: UUID
    name: str
    subtitle: str | None = None
    description: str | None
    author: str | None = None
    date: Date | None = None
    genre: str | None = None
    difficulty: str | None = None
    print_settings: SongbookPrintSettings = Field(default_factory=SongbookPrintSettings)
    has_cover_image: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("print_settings", mode="before")
    @classmethod
    def _null_print_settings_to_empty(cls, value: object) -> object:
        return {} if value is None else value


class SongbookEntryOut(BaseModel):
    id: UUID
    song_id: UUID
    songbook_id: UUID
    sort_order: int
    transpose: int
    double_column: int
    capo: int | None = None
    song: SongOut | None = None

    model_config = {"from_attributes": True}


class SongbookEntryUpdate(BaseModel):
    sort_order: int | None = None
    transpose: int | None = Field(None, ge=-11, le=11)
    double_column: bool | None = None
    # An explicit null resets the entry to the song's own capo.
    capo: int | None = Field(None, ge=0, le=11)


class SongbookOrderUpdate(BaseModel):
    entry_ids: list[UUID]


class SongbookDetailOut(SongbookOut):
    # Entries of deleted songs stay stored but are not shown.
    entries: list[SongbookEntryOut] = Field(validation_alias="visible_entries")
