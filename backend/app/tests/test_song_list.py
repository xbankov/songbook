"""Checks for the sort and order parameters of GET /api/songs."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.database import get_db
from app.main import app
from app.services.auth import create_access_token


class _Result:
    def all(self):
        return []


class _Session:
    """Records the statements the endpoint runs and returns no rows."""

    def __init__(self):
        self.statements: list = []

    async def execute(self, statement, *args, **kwargs):
        self.statements.append(statement)
        return _Result()


def _list(params: dict[str, str]) -> tuple[int, _Session]:
    db = _Session()

    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).get(
            "/api/songs",
            params=params,
            headers={"Authorization": f"Bearer {create_access_token()}"},
        )
    finally:
        app.dependency_overrides.clear()
    return response.status_code, db


def _order_by(db: _Session) -> str:
    (statement,) = db.statements
    sql = str(statement.compile(dialect=postgresql.dialect()))
    return sql.split("ORDER BY", 1)[1].split("LIMIT", 1)[0].strip()


@pytest.mark.parametrize("sort", ["title", "artist", "created_at", "updated_at"])
@pytest.mark.parametrize("order", ["asc", "desc"])
def test_list_sorts_by_each_allowed_column(sort: str, order: str):
    status, db = _list({"sort": sort, "order": order})

    assert status == 200
    assert _order_by(db) == f"songs.{sort} {order.upper()}, songs.id {order.upper()}"


def test_list_defaults_to_newest_updated_first():
    status, db = _list({})

    assert status == 200
    assert _order_by(db) == "songs.updated_at DESC, songs.id DESC"


@pytest.mark.parametrize(
    "params",
    [
        {"sort": "metadata"},
        {"sort": "tags"},
        {"sort": "id"},
        {"sort": ""},
        {"order": "sideways"},
        {"order": "ASC"},
    ],
)
def test_list_rejects_an_unknown_sort_or_order(params: dict[str, str]):
    status, db = _list(params)

    assert status == 422
    assert db.statements == []
