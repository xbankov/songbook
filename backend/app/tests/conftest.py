import pytest

from app.services import spotify_links


@pytest.fixture(autouse=True)
def _no_spotify_lookup(request: pytest.FixtureRequest, monkeypatch) -> None:
    """Turn off the Spotify lookup that runs when songs are created or imported.

    Most route tests use small fake sessions that cannot answer its queries.
    Tests marked spotify_lookup keep it.
    """
    if request.node.get_closest_marker("spotify_lookup") is not None:
        return

    async def off(db) -> bool:
        return False

    monkeypatch.setattr(spotify_links, "find_links_enabled", off)
