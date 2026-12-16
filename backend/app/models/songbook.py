import uuid
from datetime import datetime, timezone

from app.database import Base
from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import deferred, relationship


class Songbook(Base):
    __tablename__ = "songbooks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(512), nullable=False)
    # A second line under the title on the songbook page and the PDF cover.
    subtitle = Column(String(512), nullable=True)
    description = Column(Text, nullable=True, default="")
    # Songbook metadata (#89), shown on the songbook page and the PDF cover.
    author = Column(String(256), nullable=True)
    date = Column(Date, nullable=True)
    genre = Column(String(128), nullable=True)
    difficulty = Column(String(64), nullable=True)
    # Which chord diagrams the songbook shows: none, uncommon, or all.
    chord_diagrams = Column(
        String(16), nullable=False, default="none", server_default="none"
    )
    # The songbook's own print layout. Missing keys, or NULL, follow the
    # global settings, so a songbook prints as before until someone sets them.
    print_settings = Column(JSONB, nullable=True)
    # The picture on the PDF cover. It is stored in the database so a backup
    # includes it, and deferred so lists and edits do not load the bytes.
    cover_image = deferred(Column(LargeBinary, nullable=True))
    # Media type of cover_image; NULL means the songbook has no cover image.
    cover_image_type = Column(String(32), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    entries = relationship(
        "SongbookEntry",
        back_populates="songbook",
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    @property
    def has_cover_image(self) -> bool:
        return self.cover_image_type is not None


class SongbookEntry(Base):
    __tablename__ = "songbook_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    songbook_id = Column(
        UUID(as_uuid=True),
        ForeignKey("songbooks.id", ondelete="CASCADE"),
        nullable=False,
    )
    song_id = Column(
        UUID(as_uuid=True), ForeignKey("songs.id", ondelete="CASCADE"), nullable=False
    )
    sort_order = Column(Integer, nullable=False, default=0)
    transpose = Column(Integer, nullable=False, default=0)
    double_column = Column(Integer, nullable=False, default=0)
    # Capo for this songbook only; NULL follows the song's own capo, so
    # existing entries and later edits to the song keep the song's shapes.
    capo = Column(Integer, nullable=True)

    songbook = relationship("Songbook", back_populates="entries", lazy="selectin")
    song = relationship("Song", lazy="selectin")
