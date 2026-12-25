import uuid

from sqlalchemy import Boolean, Column, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID

from app.database import Base


class Settings(Base):
    __tablename__ = "settings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transpose = Column(Integer, nullable=False, default=0)
    double_column = Column(Integer, nullable=False, default=0)
    font = Column(String(128), nullable=False, default="DejaVu Sans Mono")
    font_size = Column(Integer, nullable=False, default=9)
    display_mode = Column(String(16), nullable=False, default="above")
    # New and imported songs get a Spotify link from the local catalog when
    # the match is certain. Off keeps every Spotify link a manual one.
    find_spotify_links = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
