"""Where a songbook keeps the entries of deleted songs when its list changes."""

import uuid
from datetime import datetime, timezone

from app.models.song import Song
from app.models.songbook import Songbook, SongbookEntry


def _entry(name: str, order: int, hidden: bool = False) -> SongbookEntry:
    deleted_at = datetime.now(timezone.utc) if hidden else None
    song = Song(title=name, artist="Artist", deleted_at=deleted_at)
    entry = SongbookEntry(id=uuid.uuid4(), sort_order=order, song=song)
    # Only for the assertions; not a mapped column.
    entry.name = name
    return entry


def _names(entries: list[SongbookEntry]) -> list[str]:
    return [entry.name for entry in entries]


def _songbook(*entries: SongbookEntry) -> Songbook:
    return Songbook(name="Book", entries=list(entries))


def test_a_reorder_keeps_hidden_entries_after_their_neighbour():
    a, hidden, b = _entry("a", 0), _entry("h", 1, hidden=True), _entry("b", 2)
    songbook = _songbook(a, hidden, b)

    assert _names(songbook.with_hidden_entries([b, a])) == ["b", "a", "h"]


def test_hidden_entries_before_any_listed_entry_go_first():
    hidden, a = _entry("h", 0, hidden=True), _entry("a", 1)
    songbook = _songbook(hidden, a)

    assert _names(songbook.with_hidden_entries([a])) == ["h", "a"]


def test_a_removed_neighbour_passes_its_hidden_entries_to_the_one_before():
    a, b = _entry("a", 0), _entry("b", 1)
    first, second = _entry("h1", 2, hidden=True), _entry("h2", 3, hidden=True)
    c = _entry("c", 4)
    songbook = _songbook(a, b, first, second, c)

    # b is removed: its hidden followers move up behind a, in stored order.
    assert _names(songbook.with_hidden_entries([c, a])) == ["c", "a", "h1", "h2"]


def test_new_entries_and_a_listed_hidden_entry_take_their_given_place():
    a, hidden, b = _entry("a", 0), _entry("h", 1, hidden=True), _entry("b", 2)
    songbook = _songbook(a, hidden, b)
    new = _entry("n", 0)

    # A listed hidden entry is placed where the list puts it, not added twice.
    assert _names(songbook.with_hidden_entries([new, hidden, a])) == ["n", "h", "a"]
