import asyncio

import pytest
from app.config import settings
from app.database import get_db
from app.dependencies import require_auth
from app.main import app as main_app
from app.services import auth as auth_service
from app.services.auth import create_access_token, verify_credentials
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

PROTECTED_GET_PATHS = [
    "/api/songs",
    "/api/songs/00000000-0000-0000-0000-000000000000/versions",
    "/api/songbooks",
    "/api/artists",
    "/api/settings",
    "/api/backup/list",
    "/api/search?q=ab",
    "/api/tags",
    "/api/export/song/00000000-0000-0000-0000-000000000000/pdf",
    "/api/export/songbook/00000000-0000-0000-0000-000000000000/pdf",
]


@pytest.fixture
def client() -> TestClient:
    # TestClient is used without a context manager, so the DB lifespan does not
    # run; anonymous requests are rejected before any DB access.
    return TestClient(main_app)


def auth_header() -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token()}"}


@pytest.mark.parametrize("path", PROTECTED_GET_PATHS)
def test_protected_get_requires_auth(client: TestClient, path: str):
    assert client.get(path).status_code == 401


def test_protected_post_requires_auth(client: TestClient):
    response = client.post(
        "/api/songs/import", params={"url": "https://example.com/song"}
    )
    assert response.status_code == 401


def test_health_and_login_stay_public(client: TestClient):
    assert client.get("/api/health").status_code == 200
    # 401 comes from the login handler, not from the auth dependency.
    response = client.post(
        "/api/auth/login", json={"username": "wrong", "password": "wrong"}
    )
    assert response.status_code == 401


def test_api_docs_stay_public(client: TestClient):
    assert client.get("/api/openapi.json").status_code == 200
    assert client.get("/api/docs").status_code == 200


def test_require_auth_accepts_a_valid_token():
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=create_access_token()
    )
    assert asyncio.run(require_auth(credentials)) is None


def test_require_auth_rejects_missing_credentials():
    with pytest.raises(HTTPException) as exc:
        asyncio.run(require_auth(None))
    assert exc.value.status_code == 401


def test_require_auth_rejects_an_invalid_token():
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials="not-a-token"
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(require_auth(credentials))
    assert exc.value.status_code == 401


class _FakeScalars:
    def all(self):
        return []


class _FakeResult:
    def scalars(self):
        return _FakeScalars()

    def all(self):
        return []

    def scalar_one(self):
        return 0


class _FakeSession:
    async def execute(self, *args, **kwargs):
        return _FakeResult()


async def _override_get_db():
    yield _FakeSession()


def test_authenticated_request_succeeds():
    main_app.dependency_overrides[get_db] = _override_get_db
    try:
        response = TestClient(main_app).get("/api/songs", headers=auth_header())
        assert response.status_code == 200
        assert response.json() == []
        assert response.headers["X-Total-Count"] == "0"
    finally:
        main_app.dependency_overrides.clear()


def test_authenticated_tags_request_succeeds():
    main_app.dependency_overrides[get_db] = _override_get_db
    try:
        response = TestClient(main_app).get("/api/tags", headers=auth_header())
        assert response.status_code == 200
        assert response.json() == []
    finally:
        main_app.dependency_overrides.clear()


def test_verify_credentials_accepts_the_configured_pair(monkeypatch):
    monkeypatch.setattr(settings, "auth_username", "admin")
    monkeypatch.setattr(settings, "auth_password", "s3cret-Žluťoučký")
    assert verify_credentials("admin", "s3cret-Žluťoučký") is True


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("admin", "wrong"),
        ("wrong", "s3cret-Žluťoučký"),
        ("", ""),
        ("admin", "s3cret-Žluťoučk"),
        ("admin", "s3cret-Žluťoučký "),
    ],
)
def test_verify_credentials_rejects_wrong_values(monkeypatch, username, password):
    monkeypatch.setattr(settings, "auth_username", "admin")
    monkeypatch.setattr(settings, "auth_password", "s3cret-Žluťoučký")
    assert verify_credentials(username, password) is False


def test_verify_credentials_compares_both_fields_in_constant_time(monkeypatch):
    calls: list[tuple[bytes, bytes]] = []

    def fake_compare_digest(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return a == b

    monkeypatch.setattr(settings, "auth_username", "admin")
    monkeypatch.setattr(settings, "auth_password", "pw")
    monkeypatch.setattr(auth_service.secrets, "compare_digest", fake_compare_digest)

    # A wrong username must not skip the password comparison.
    assert verify_credentials("nobody", "pw") is False
    assert calls == [(b"nobody", b"admin"), (b"pw", b"pw")]
