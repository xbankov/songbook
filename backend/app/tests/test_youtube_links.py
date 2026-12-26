"""Finding a song's YouTube video in the local catalog (#198)."""

import asyncio
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.migrate import upgrade_database
from app.models.catalog import CatalogSong
from app.services.catalog import import_catalog
from app.services.youtube_links import (
    YoutubeLinkExistsError,
    attach_youtube_video,
    find_youtube_videos,
    set_manual_youtube_url,
    youtube_search_url,
)
from app.tests.test_catalog import DATABASE_URL, EMPTY_ROW, _write, needs_postgres
from app.tests.test_spotify_links import _call, _Session, _song

VIDEO = "CDdvReNKKuk"
OTHER = "dQw4w9WgXcQ"
THIRD = "9bZkp7q19f0"
FOURTH = "kJQP7kiw5Fk"
WATCH = f"https://www.youtube.com/watch?v={VIDEO}"


def _video(wikidata_id: str, video: str | None, artist: str | None = "Abba"):
    return CatalogSong(
        wikidata_id=wikidata_id,
        title="Dancing Queen",
        artist=artist,
        youtube_video_id=video,
    )


def _found(confidence: str, video: str = VIDEO) -> dict:
    return {
        "source": "catalog",
        "confidence": confidence,
        "found_on": datetime.now(UTC).date().isoformat(),
        "video_id": video,
        "wikidata_id": "Q1",
        "title": "Dancing Queen",
        "artist": "Abba",
    }


async def test_one_video_by_the_artist_is_a_certain_match():
    db = _Session(answers=[[_video("Q1", VIDEO), _video("Q2", VIDEO)]])

    lookup = await find_youtube_videos(db, "Dancing Queen!", "ABBA")

    assert lookup.match.wikidata_id == "Q1"
    assert lookup.candidates == []
    [query] = db.queries
    assert "catalog_songs.youtube_video_id IS NOT NULL" in query
    assert "spotify_track_id" not in query.split("WHERE")[1]


async def test_several_videos_are_only_offered_and_capped():
    by_artist = [_video("Q1", VIDEO), _video("Q2", OTHER)]
    by_title = [_video("Q3", THIRD, "X"), _video("Q4", FOURTH, "Y")]
    db = _Session(answers=[by_artist, by_title])

    lookup = await find_youtube_videos(db, "Dancing Queen", "Abba")

    assert lookup.match is None
    assert [c.youtube_video_id for c in lookup.candidates] == [VIDEO, OTHER, THIRD]


@pytest.mark.parametrize("artist", [None, "Unknown"])
async def test_without_an_artist_a_video_is_only_offered(artist):
    db = _Session(answers=[[_video("Q1", VIDEO)]])

    lookup = await find_youtube_videos(db, "Dancing Queen", artist)

    assert lookup.match is None
    assert [c.wikidata_id for c in lookup.candidates] == ["Q1"]


def test_the_search_link_names_the_artist_and_title():
    url = youtube_search_url("Dancing Queen & Co", " ABBA ")

    parsed = urlparse(url)
    assert (parsed.scheme, parsed.netloc, parsed.path) == (
        "https",
        "www.youtube.com",
        "/results",
    )
    assert parse_qs(parsed.query) == {"search_query": ["ABBA Dancing Queen & Co"]}
    assert youtube_search_url("Píseň", None).endswith("search_query=P%C3%ADse%C5%88")


def test_attaching_records_how_the_video_was_found():
    song = _song({"notes": "x"})

    attach_youtube_video(song, _video("Q1", VIDEO), "high")

    assert song.metadata_ == {
        "notes": "x",
        "youtube_url": WATCH,
        "youtube_found": _found("high"),
    }


def test_attaching_never_replaces_a_youtube_link():
    stored = {"youtube_url": f"https://www.youtube.com/watch?v={OTHER}"}
    song = _song(dict(stored))

    with pytest.raises(YoutubeLinkExistsError):
        attach_youtube_video(song, _video("Q1", VIDEO), "chosen")
    assert song.metadata_ == stored


@pytest.mark.parametrize("video", [None, "<script>xx"])
def test_attaching_needs_a_valid_video(video):
    song = _song({})

    with pytest.raises(ValueError, match="no YouTube video"):
        attach_youtube_video(song, _video("Q1", video), "high")
    assert song.metadata_ == {}


def test_a_manual_link_drops_the_record_of_another_video():
    found = {"youtube_url": WATCH, "youtube_found": _found("high")}

    same = dict(found)
    set_manual_youtube_url(same, WATCH)
    assert same == found

    changed = dict(found)
    set_manual_youtube_url(changed, f"https://www.youtube.com/watch?v={OTHER}")
    assert changed == {"youtube_url": f"https://www.youtube.com/watch?v={OTHER}"}

    cleared = dict(found)
    set_manual_youtube_url(cleared, None)
    assert cleared == {}


def test_the_suggest_route_attaches_a_certain_match():
    song = _song({})
    session = _Session(song, answers=[[_video("Q1", VIDEO)]])

    response = _call("POST", f"/api/songs/{song.id}/youtube/suggest", session)

    assert response.status_code == 200
    body = response.json()
    assert body["found"] == {
        "wikidata_id": "Q1",
        "title": "Dancing Queen",
        "artist": "Abba",
        "youtube_video_id": VIDEO,
    }
    assert body["candidates"] == []
    assert body["search_url"].startswith("https://www.youtube.com/results?")
    assert body["song"]["metadata"]["youtube_url"] == WATCH
    assert body["song"]["metadata"]["youtube_found"]["confidence"] == "high"
    # A link lives in metadata, so it does not create a new version.
    assert body["song"]["version"] == 2
    assert session.flushed
    # Two lookups for one song must not both attach a video.
    assert session.statements[0]._for_update_arg is not None


def test_the_suggest_route_offers_candidates_without_saving():
    song = _song({})
    session = _Session(song, answers=[[], [_video("Q1", VIDEO, "Other")]])

    response = _call("POST", f"/api/songs/{song.id}/youtube/suggest", session)

    assert response.status_code == 200
    body = response.json()
    assert body["found"] is None
    assert [c["youtube_video_id"] for c in body["candidates"]] == [VIDEO]
    assert song.metadata_ == {}
    assert not session.flushed


def test_the_suggest_route_offers_a_search_when_nothing_is_found():
    song = _song({})
    session = _Session(song, answers=[[], []])

    response = _call("POST", f"/api/songs/{song.id}/youtube/suggest", session)

    assert response.status_code == 200
    body = response.json()
    assert body["found"] is None
    assert body["candidates"] == []
    assert parse_qs(urlparse(body["search_url"]).query) == {
        "search_query": ["ABBA Dancing  queen!"]
    }


def test_the_suggest_route_keeps_a_manual_link():
    stored = {"youtube_url": f"https://www.youtube.com/watch?v={OTHER}"}
    song = _song(dict(stored))
    session = _Session(song)

    response = _call("POST", f"/api/songs/{song.id}/youtube/suggest", session)

    assert response.status_code == 409
    assert "Remove it" in response.json()["detail"]
    assert session.queries == []
    assert song.metadata_ == stored


def test_choosing_a_candidate_attaches_it():
    song = _song({})
    session = _Session(song, catalog={"Q1": _video("Q1", VIDEO)})

    response = _call(
        "PUT", f"/api/songs/{song.id}/youtube/choice", session, {"wikidata_id": "Q1"}
    )

    assert response.status_code == 200
    metadata = response.json()["metadata"]
    assert metadata["youtube_url"] == WATCH
    assert metadata["youtube_found"] == _found("chosen")


@pytest.mark.parametrize("catalog", [{}, {"Q1": _video("Q1", None)}])
def test_choosing_a_video_the_catalog_lacks_is_refused(catalog):
    song = _song({})
    session = _Session(song, catalog=catalog)

    response = _call(
        "PUT", f"/api/songs/{song.id}/youtube/choice", session, {"wikidata_id": "Q1"}
    )

    assert response.status_code == 404
    assert "Look up the video again" in response.json()["detail"]
    assert song.metadata_ == {}


def test_choosing_never_replaces_a_youtube_link():
    stored = {"youtube_url": f"https://www.youtube.com/watch?v={OTHER}"}
    song = _song(dict(stored))
    session = _Session(song, catalog={"Q1": _video("Q1", VIDEO)})

    response = _call(
        "PUT", f"/api/songs/{song.id}/youtube/choice", session, {"wikidata_id": "Q1"}
    )

    assert response.status_code == 409
    assert song.metadata_ == stored


@pytest.mark.parametrize("wikidata_id", ["", "Q0", "Q1 OR 1=1"])
def test_choosing_checks_the_catalog_id(wikidata_id):
    song = _song({})

    response = _call(
        "PUT",
        f"/api/songs/{song.id}/youtube/choice",
        _Session(song),
        {"wikidata_id": wikidata_id},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("method", "path"), [("POST", "youtube/suggest"), ("PUT", "youtube/choice")]
)
def test_the_youtube_lookup_routes_need_a_login(method, path):
    song = _song({})

    response = _call(
        method,
        f"/api/songs/{song.id}/{path}",
        _Session(song),
        {"wikidata_id": "Q1"},
        token=False,
    )

    assert response.status_code == 401


def test_a_manual_change_through_the_route_drops_the_found_record():
    song = _song({"youtube_url": WATCH, "youtube_found": _found("high")})

    response = _call(
        "PUT",
        f"/api/songs/{song.id}/youtube",
        _Session(song),
        {"url": f"https://youtu.be/{OTHER}"},
    )

    assert response.status_code == 200
    assert response.json()["metadata"] == {
        "youtube_url": f"https://www.youtube.com/watch?v={OTHER}"
    }


@needs_postgres
async def test_the_lookup_reads_the_imported_catalog(tmp_path):
    await asyncio.to_thread(upgrade_database, DATABASE_URL)
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    queen = EMPTY_ROW | {"title": "Dancing Queen", "artist": "ABBA"}
    rows = [
        queen | {"wikidata_id": "Q1", "youtube_video_id": VIDEO, "popularity": "9"},
        queen
        | {"wikidata_id": "Q2", "artist": "Cover Band", "youtube_video_id": OTHER},
        queen | {"wikidata_id": "Q3", "artist": "No Video"},
    ]
    try:
        async with session_factory() as db, db.begin():
            await import_catalog(db, _write(tmp_path, rows))

        async with session_factory() as db:
            certain = await find_youtube_videos(db, "dancing queen", "Abba")
            other = await find_youtube_videos(db, "Dancing Queen", "No Video")

        assert certain.match.wikidata_id == "Q1"
        assert other.match is None
        assert [c.wikidata_id for c in other.candidates] == ["Q1", "Q2"]
    finally:
        async with session_factory() as db, db.begin():
            await db.execute(delete(CatalogSong))
        await engine.dispose()
