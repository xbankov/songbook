"""The shared song lookup used by the song routers."""

import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.dependencies import load_song, load_song_for_update
from app.models.song import Song


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, song: Song | None):
        self.song = song
        self.statements: list = []

    async def execute(self, statement):
        self.statements.append(statement)
        return _Result(self.song)


@pytest.mark.parametrize("dependency", [load_song, load_song_for_update])
def test_returns_the_song(dependency):
    song = Song(id=uuid4(), title="Song", artist="Artist", body="")
    db = _Session(song)

    assert asyncio.run(dependency(song.id, db)) is song


@pytest.mark.parametrize("dependency", [load_song, load_song_for_update])
def test_missing_song_is_404(dependency):
    with pytest.raises(HTTPException) as error:
        asyncio.run(dependency(uuid4(), _Session(None)))

    assert error.value.status_code == 404
    assert error.value.detail == "Song not found"


def test_only_the_update_variant_locks_the_row():
    song = Song(id=uuid4(), title="Song", artist="Artist", body="")
    plain, locked = _Session(song), _Session(song)

    asyncio.run(load_song(song.id, plain))
    asyncio.run(load_song_for_update(song.id, locked))

    assert plain.statements[0]._for_update_arg is None
    assert locked.statements[0]._for_update_arg is not None
