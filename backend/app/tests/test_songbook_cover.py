"""Songbook cover image upload, download and delete."""

import io
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFile
from sqlalchemy import inspect

from app.api import songbook_cover
from app.database import get_db
from app.main import app
from app.models.songbook import Songbook
from app.services import cover_image
from app.services.auth import create_access_token
from app.services.cover_image import InvalidCoverImageError, cover_image_media_type

OLD_UPDATE = datetime(2026, 1, 1, tzinfo=UTC)


def _image(image_format: str = "PNG", size: tuple[int, int] = (40, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.effect_noise(size, 50).convert("RGB").save(buffer, image_format)
    return buffer.getvalue()


def _songbook(**fields) -> Songbook:
    songbook = Songbook(
        id=uuid4(),
        name="Book",
        description="",
        created_at=OLD_UPDATE,
        updated_at=OLD_UPDATE,
        **fields,
    )
    songbook.entries = []
    return songbook


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, songbook: Songbook | None):
        self.songbook = songbook

    async def execute(self, *args, **kwargs):
        return _Result(self.songbook)

    async def flush(self):
        pass


@pytest.fixture
def request_cover():
    """Send a cover image request for a songbook held in memory."""

    def send(method: str, songbook: Songbook | None, **kwargs):
        async def override_get_db():
            yield _Session(songbook)

        app.dependency_overrides[get_db] = override_get_db
        songbook_id = songbook.id if songbook else uuid4()
        return TestClient(app).request(
            method,
            f"/api/songbooks/{songbook_id}/cover-image",
            headers={"Authorization": f"Bearer {create_access_token()}"},
            **kwargs,
        )

    yield send
    app.dependency_overrides.clear()


def _file(content: bytes, name: str = "cover.png") -> dict:
    return {"file": (name, content, "image/png")}


@pytest.mark.parametrize(
    ("image_format", "media_type"),
    [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")],
)
def test_upload_stores_the_image_with_the_type_of_its_content(
    request_cover, image_format, media_type
):
    songbook = _songbook()
    content = _image(image_format)

    # The file name and declared type are wrong on purpose.
    response = request_cover("POST", songbook, files=_file(content, "cover.html"))

    assert response.status_code == 200
    assert response.json()["has_cover_image"] is True
    assert songbook.cover_image == content
    assert songbook.cover_image_type == media_type
    assert songbook.updated_at > OLD_UPDATE


def test_upload_accepts_a_jpeg_that_holds_a_second_picture(request_cover):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(
        buffer,
        "MPO",
        save_all=True,
        append_images=[Image.new("RGB", (20, 15), "blue")],
    )
    content = buffer.getvalue()
    with Image.open(io.BytesIO(content), formats=["JPEG"]) as image:
        assert image.format == "MPO"
    songbook = _songbook()

    response = request_cover("POST", songbook, files=_file(content, "photo.jpg"))

    assert response.status_code == 200
    assert songbook.cover_image == content
    assert songbook.cover_image_type == "image/jpeg"


def test_download_returns_the_stored_image(request_cover):
    content = _image()
    songbook = _songbook(cover_image=content, cover_image_type="image/png")

    response = request_cover("GET", songbook)

    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_delete_removes_the_image_and_can_be_repeated(request_cover):
    songbook = _songbook(cover_image=_image(), cover_image_type="image/png")

    first = request_cover("DELETE", songbook)
    updated_at = songbook.updated_at
    second = request_cover("DELETE", songbook)

    assert first.status_code == second.status_code == 200
    assert second.json()["has_cover_image"] is False
    assert songbook.cover_image is None
    assert songbook.cover_image_type is None
    assert songbook.updated_at == updated_at > OLD_UPDATE


def test_download_without_an_image_is_not_found(request_cover):
    response = request_cover("GET", _songbook())

    assert response.status_code == 404
    assert response.json()["detail"] == "This songbook has no cover image"


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_unknown_songbook_is_not_found(request_cover, method):
    files = _file(_image()) if method == "POST" else None

    response = request_cover(method, None, files=files)

    assert response.status_code == 404
    assert response.json()["detail"] == "Songbook not found"


@pytest.mark.parametrize(
    ("content", "detail"),
    [
        (b"", "The file is empty."),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "Choose a JPEG, PNG or WebP"),
        (_image("GIF"), "Choose a JPEG, PNG or WebP"),
        (_image("PNG")[:-200], "damaged"),
        (_image("JPEG")[:-200], "damaged"),
    ],
)
def test_upload_refuses_unusable_files_and_keeps_the_old_image(
    request_cover, content, detail
):
    old = _image()
    songbook = _songbook(cover_image=old, cover_image_type="image/png")

    response = request_cover("POST", songbook, files=_file(content))

    assert response.status_code == 400
    assert detail in response.json()["detail"]
    assert songbook.cover_image == old
    assert songbook.updated_at == OLD_UPDATE


def test_upload_refuses_a_file_over_the_limit(request_cover, monkeypatch):
    monkeypatch.setattr(songbook_cover, "MAX_COVER_IMAGE_BYTES", 10)
    songbook = _songbook()

    response = request_cover("POST", songbook, files=_file(_image()))

    assert response.status_code == 413
    assert "The limit is 10 MB" in response.json()["detail"]
    assert songbook.cover_image is None


def test_upload_length_is_checked_before_the_body_is_parsed(request_cover):
    response = request_cover("POST", _songbook(), content=iter([b"x"]))

    assert response.status_code == 411


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_cover_image_requires_login(method):
    response = TestClient(app).request(method, f"/api/songbooks/{uuid4()}/cover-image")

    assert response.status_code == 401


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP"])
def test_cut_off_image_is_refused_when_pillow_accepts_truncated_files(
    monkeypatch, image_format
):
    # WeasyPrint turns this on for the whole process when it is imported.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    content = _image(image_format, size=(200, 150))

    with pytest.raises(InvalidCoverImageError, match="damaged"):
        cover_image_media_type(content[: len(content) // 2])


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP"])
def test_whole_image_is_accepted_when_pillow_accepts_truncated_files(
    monkeypatch, image_format
):
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)

    assert cover_image_media_type(_image(image_format)).startswith("image/")


def test_image_with_too_many_pixels_is_refused(monkeypatch):
    monkeypatch.setattr(cover_image, "MAX_COVER_IMAGE_PIXELS", 100)

    with pytest.raises(InvalidCoverImageError, match="too many pixels"):
        cover_image_media_type(_image())


def test_decompression_bomb_is_refused(monkeypatch):
    # Pillow has its own limit and raises while it reads the header.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)

    with pytest.raises(InvalidCoverImageError, match="too many pixels"):
        cover_image_media_type(_image())


def test_songbook_queries_do_not_load_the_image_bytes():
    assert inspect(Songbook).column_attrs["cover_image"].deferred
