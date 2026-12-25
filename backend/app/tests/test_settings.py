"""The global settings API."""

import uuid

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models.settings import Settings
from app.tests.test_auth import auth_header


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def execute(self, *args, **kwargs):
        return _Result(self.settings)

    async def flush(self):
        pass

    async def refresh(self, obj):
        pass


def _settings(**overrides) -> Settings:
    values = {
        "id": uuid.uuid4(),
        "transpose": 0,
        "double_column": 0,
        "font": "DejaVu Sans Mono",
        "font_size": 9,
        "display_mode": "above",
        "find_spotify_links": True,
    }
    return Settings(**(values | overrides))


def _call(method: str, settings: Settings, json=None):
    async def override_get_db():
        yield _Session(settings)

    app.dependency_overrides[get_db] = override_get_db
    try:
        return TestClient(app).request(
            method, "/api/settings", json=json, headers=auth_header()
        )
    finally:
        app.dependency_overrides.clear()


def test_the_settings_say_whether_spotify_links_are_found():
    response = _call("GET", _settings(find_spotify_links=False))

    assert response.status_code == 200
    assert response.json()["find_spotify_links"] is False


def test_finding_spotify_links_can_be_turned_off_alone():
    settings = _settings(font_size=12)

    response = _call("PUT", settings, {"find_spotify_links": False})

    assert response.status_code == 200
    assert response.json()["find_spotify_links"] is False
    assert settings.find_spotify_links is False
    assert settings.font_size == 12
