import uuid
from datetime import datetime, timezone

from app.config import settings
from app.database import Base
from app.models.tag import song_tags
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship


class Song(Base):
    __tablename__ = "songs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title = Column(String(512), nullable=False, index=True)
    artist = Column(String(512), nullable=False, index=True, default="Unknown")
    capo = Column(Integer, nullable=False, default=0)
    key = Column(String(16), nullable=True)
    body = Column(Text, nullable=False, default="")
    metadata_ = Column("metadata", JSONB, nullable=False, default=dict)
    version = Column(Integer, nullable=False, default=1)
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
    # Set while the song is deleted. The row stays, so sync clients learn of the
    # delete and a later change from one of them can bring the song back.
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    versions = relationship(
        "SongVersion",
        back_populates="song",
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    tabs = relationship(
        "SongTab",
        back_populates="song",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SongTab.created_at",
    )
    sources = relationship(
        "SongSource",
        back_populates="song",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SongSource.fetched_at",
    )
    songbook_entries = relationship(
        "SongbookEntry",
        back_populates="song",
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    tags = relationship(
        "Tag",
        secondary=song_tags,
        back_populates="songs",
        lazy="selectin",
    )

    def current_version(self) -> "SongVersion":
        """A version history row with the song's text as it is now.

        Every change that bumps `version` adds one, so the history can show
        and restore each stored state.
        """
        return SongVersion(
            song_id=self.id,
            version=self.version,
            title=self.title,
            artist=self.artist,
            capo=self.capo,
            key=self.key,
            body=self.body,
        )


class SongVersion(Base):
    __tablename__ = "song_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    song_id = Column(
        UUID(as_uuid=True), ForeignKey("songs.id", ondelete="CASCADE"), nullable=False
    )
    version = Column(Integer, nullable=False)
    title = Column(String(512), nullable=False)
    artist = Column(String(512), nullable=False)
    capo = Column(Integer, nullable=False, default=0)
    key = Column(String(16), nullable=True)
    body = Column(Text, nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (UniqueConstraint("song_id", "version", name="uq_song_version"),)

    song = relationship("Song", back_populates="versions", lazy="selectin")

    @property
    def author(self) -> str:
        # Single-user: every version belongs to the configured user.
        return settings.auth_username


class SongTab(Base):
    """A Guitar Pro or MusicXML score file attached to a song (#182)."""

    __tablename__ = "song_tabs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    song_id = Column(
        UUID(as_uuid=True),
        ForeignKey("songs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename = Column(String(512), nullable=False)
    format = Column(String(16), nullable=False)
    size = Column(Integer, nullable=False)
    checksum = Column(String(64), nullable=False)
    # Stored in the database so a database backup/restore includes the tab
    # bytes and the row cannot outlive its file.
    content = Column(LargeBinary, nullable=False)
    is_default = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        # At most one default tab per song. The API clears the old default
        # before setting a new one.
        Index(
            "uq_song_tabs_default",
            "song_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    song = relationship("Song", back_populates="tabs")


class SongSource(Base):
    """Where a song came from, for provenance and refresh (#152)."""

    __tablename__ = "song_sources"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    song_id = Column(
        UUID(as_uuid=True),
        ForeignKey("songs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_type = Column(String(32), nullable=False)
    source_url = Column(String(2048), nullable=True)
    fetched_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    content_hash = Column(String(64), nullable=True)
    parser_version = Column(String(32), nullable=True)

    __table_args__ = (
        UniqueConstraint("song_id", "source_url", name="uq_song_source_url"),
    )

    song = relationship("Song", back_populates="sources")
