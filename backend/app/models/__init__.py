from app.models.catalog import CatalogSong
from app.models.settings import Settings
from app.models.song import Song, SongSource, SongTab, SongVersion
from app.models.songbook import Songbook, SongbookEntry
from app.models.sync import SyncChange, SyncMutation, SyncState
from app.models.tag import Tag, song_tags

__all__ = [
    "CatalogSong",
    "Settings",
    "Song",
    "SongSource",
    "SongTab",
    "SongVersion",
    "Songbook",
    "SongbookEntry",
    "SyncChange",
    "SyncMutation",
    "SyncState",
    "Tag",
    "song_tags",
]

# Registers the flush hook that records changes for sync. It lives here so
# every process that loads the models (API, worker, scripts) records them.
import app.services.sync_changes  # noqa: E402, F401  isort: skip
