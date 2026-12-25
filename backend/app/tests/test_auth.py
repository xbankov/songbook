import asyncio
import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.config import settings
from app.database import get_db
from app.dependencies import require_auth
from app.main import app as main_app
from app.services import auth as auth_service
from app.services.auth import create_access_token, verify_credentials
from app.services.login_limiter import LoginRateLimiter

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


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def login_clock(monkeypatch) -> FakeClock:
    # Each test gets its own limiter, so failed logins in one test cannot
    # block another.
    clock = FakeClock()
    monkeypatch.setattr(auth_api, "login_limiter", LoginRateLimiter(clock=clock))
    return clock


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


def _login(client: TestClient, password: str):
    return client.post(
        "/api/auth/login", json={"username": "admin", "password": password}
    )


@pytest.fixture
def known_credentials(monkeypatch) -> None:
    monkeypatch.setattr(settings, "auth_username", "admin")
    monkeypatch.setattr(settings, "auth_password", "right")


def test_sixth_failed_login_within_a_minute_is_refused(
    client: TestClient, known_credentials, login_clock: FakeClock
):
    for _ in range(5):
        assert _login(client, "wrong").status_code == 401
        login_clock.now += 5

    response = _login(client, "wrong")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "35"
    assert response.json()["detail"] == (
        "Too many failed sign-in attempts. Try again in 35 seconds."
    )


def test_correct_password_is_refused_while_blocked_and_works_after(
    client: TestClient, known_credentials, login_clock: FakeClock
):
    for _ in range(5):
        _login(client, "wrong")

    assert _login(client, "right").status_code == 429
    login_clock.now += 60
    response = _login(client, "right")
    assert response.status_code == 200
    assert response.json()["access_token"]


def test_successful_login_resets_the_failure_count(
    client: TestClient, known_credentials
):
    for _ in range(4):
        _login(client, "wrong")
    assert _login(client, "right").status_code == 200

    for _ in range(4):
        assert _login(client, "wrong").status_code == 401
    assert _login(client, "wrong").status_code == 401


def test_failed_logins_are_counted_per_client_address(known_credentials):
    attacker = TestClient(main_app, client=("203.0.113.5", 50000))
    owner = TestClient(main_app, client=("198.51.100.7", 50000))
    for _ in range(5):
        _login(attacker, "wrong")

    assert _login(attacker, "right").status_code == 429
    assert _login(owner, "right").status_code == 200


# Tokens are built by hand rather than with a JWT library, so these tests check
# the wire format the app accepts and do not depend on the library it uses.
TOKEN_TEST_SECRET = "legacy-test-secret"
FAR_FUTURE = 4102444800  # 2100-01-01

# Issued by an earlier release of the app (python-jose, HS256) with
# TOKEN_TEST_SECRET. It must keep working so upgrades do not log anyone out.
LEGACY_TOKEN = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    ".eyJyb2xlIjoiYWRtaW4iLCJleHAiOjQxMDI0NDQ4MDAsInR5cGUiOiJhY2Nlc3MifQ"
    ".5rMXt80JHPY30JggM4N1KUDBVxOGEpCFsVld4cGQO-k"
)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _token(header: dict, payload: dict, secret: str = TOKEN_TEST_SECRET) -> str:
    signing_input = (
        f"{_b64url(json.dumps(header).encode())}"
        f".{_b64url(json.dumps(payload).encode())}"
    )
    if header.get("alg") == "none":
        return f"{signing_input}."
    signature = hmac.new(
        secret.encode(), signing_input.encode(), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64url(signature)}"


@pytest.fixture
def token_secret(monkeypatch) -> None:
    monkeypatch.setattr(settings, "secret_key", TOKEN_TEST_SECRET)


def test_token_issued_by_an_earlier_release_still_authenticates(token_secret):
    payload = auth_service.decode_token(LEGACY_TOKEN)
    assert payload == {"role": "admin", "exp": FAR_FUTURE, "type": "access"}


def test_new_token_round_trips(token_secret):
    payload = auth_service.decode_token(create_access_token())
    assert payload is not None
    assert payload["type"] == "access"
    assert payload["role"] == "admin"


def test_hand_built_token_is_accepted(token_secret):
    # Guards the helper below: a correctly signed token must pass, so the
    # rejections in the other tests come from the defect each one adds.
    token = _token(
        {"alg": "HS256", "typ": "JWT"}, {"type": "access", "exp": FAR_FUTURE}
    )
    assert auth_service.decode_token(token) is not None


def test_expired_token_is_rejected(token_secret):
    token = _token(
        {"alg": "HS256", "typ": "JWT"},
        {"type": "access", "exp": int(time.time()) - 60},
    )
    assert auth_service.decode_token(token) is None


def test_token_signed_with_another_secret_is_rejected(token_secret):
    token = _token(
        {"alg": "HS256", "typ": "JWT"},
        {"type": "access", "exp": FAR_FUTURE},
        secret="some-other-secret",
    )
    assert auth_service.decode_token(token) is None


def test_token_with_a_tampered_payload_is_rejected(token_secret):
    header, _, signature = LEGACY_TOKEN.split(".")
    forged = _b64url(
        json.dumps({"role": "admin", "exp": FAR_FUTURE + 1, "type": "access"}).encode()
    )
    assert auth_service.decode_token(f"{header}.{forged}.{signature}") is None


def test_unsigned_alg_none_token_is_rejected(token_secret):
    token = _token({"alg": "none", "typ": "JWT"}, {"type": "access", "exp": FAR_FUTURE})
    assert auth_service.decode_token(token) is None


@pytest.mark.parametrize("token", ["", "not-a-token", "a.b.c", "Bearer x.y"])
def test_malformed_token_is_rejected(token_secret, token: str):
    assert auth_service.decode_token(token) is None


def test_request_with_alg_none_token_gets_401(client: TestClient, token_secret):
    token = _token({"alg": "none", "typ": "JWT"}, {"type": "access", "exp": FAR_FUTURE})
    response = client.get("/api/tags", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_health_reports_the_configured_version(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(settings, "app_version", "2.1.0")
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "version": "2.1.0"}
