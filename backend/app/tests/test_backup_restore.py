"""Restoring a backup re-runs the migrations (#69)."""

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from app.api import backup as backup_api
from app.dependencies import require_auth
from app.main import app as main_app


@pytest.mark.parametrize(
    ("dump", "drops_version"),
    [
        ("CREATE TABLE songs (id uuid);\n", True),
        ("CREATE TABLE public.alembic_version (\n    version_num varchar\n);\n", False),
        ("INSERT INTO songs VALUES ('about alembic_version');\n", True),
    ],
)
async def test_restore_migrates_and_handles_pre_alembic_dumps(
    tmp_path, monkeypatch, dump, drops_version
):
    (tmp_path / "old.sql").write_text(dump)
    monkeypatch.setattr(backup_api.settings, "backup_dir", str(tmp_path))
    commands: list[list[str]] = []
    steps: list[str] = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=0, stderr="")

    async def fake_init_db():
        steps.append("migrate")

    async def fake_rotate_epoch():
        steps.append("rotate epoch")

    monkeypatch.setattr(backup_api.subprocess, "run", fake_run)
    monkeypatch.setattr(backup_api, "init_db", fake_init_db)
    monkeypatch.setattr(backup_api, "rotate_epoch", fake_rotate_epoch)

    result = await backup_api.restore_backup("old.sql")

    assert result["status"] == "ok"
    # The migration may create sync_state, so the new epoch is written after it.
    assert steps == ["migrate", "rotate epoch"]
    assert ("DROP TABLE IF EXISTS alembic_version" in commands[0]) is drops_version
    assert "DROP TABLE IF EXISTS song_tabs CASCADE" in commands[0]
    assert "DROP TABLE IF EXISTS sync_changes, sync_state" in commands[0]
    assert "DROP SEQUENCE IF EXISTS sync_changes_seq" in commands[0]
    assert "DROP TABLE IF EXISTS sync_mutations" in commands[0]
    assert commands[0][-2:] == ["-f", str(tmp_path / "old.sql")]
    assert "ON_ERROR_STOP=1" in commands[0]
    assert "--single-transaction" in commands[0]


@pytest.mark.parametrize(
    "filename", ["../secret.sql", "link.sql", "missing.sql", "", ".", "notes.txt"]
)
async def test_backup_paths_must_stay_inside_the_backup_dir(
    tmp_path, monkeypatch, filename
):
    backups = tmp_path / "b"
    backups.mkdir()
    # Real files outside the backup dir, reachable via ../ or a symlink.
    (tmp_path / "secret.sql").write_text("secret")
    (backups / "link.sql").symlink_to(tmp_path / "secret.sql")
    (backups / "notes.txt").write_text("not a backup")
    monkeypatch.setattr(backup_api.settings, "backup_dir", str(backups))

    for endpoint in (backup_api.restore_backup, backup_api.download_backup):
        with pytest.raises(HTTPException) as error:
            await endpoint(filename)
        assert error.value.status_code == 404


async def test_download_streams_a_backup_inside_the_dir(api, tmp_path):
    (tmp_path / "ok.sql").write_text("dump")

    response = await api.get("/api/backup/download/ok.sql")

    assert response.status_code == 200
    assert response.content == b"dump"
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == 'attachment; filename="ok.sql"'


async def test_list_shows_only_sql_backups_newest_name_first(api, tmp_path):
    (tmp_path / "songbook_backup_1.sql").write_text("a")
    (tmp_path / "songbook_backup_2.sql").write_text("bb")
    (tmp_path / "notes.txt").write_text("not a backup")

    response = await api.get("/api/backup/list")

    assert response.status_code == 200
    backups = response.json()
    assert [b["filename"] for b in backups] == [
        "songbook_backup_2.sql",
        "songbook_backup_1.sql",
    ]
    assert [b["size"] for b in backups] == [2, 1]


async def test_restore_keeps_tables_the_dump_contains(tmp_path, monkeypatch):
    (tmp_path / "current.sql").write_text(
        "CREATE TABLE public.song_tabs (id uuid);\n"
        "CREATE TABLE public.sync_changes (seq bigint);\n"
        "CREATE TABLE public.sync_mutations (mutation_id uuid);\n"
        "CREATE TABLE public.alembic_version (version_num varchar);\n"
    )
    monkeypatch.setattr(backup_api.settings, "backup_dir", str(tmp_path))
    commands: list[list[str]] = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=0, stderr="")

    async def fake_init_db():
        pass

    monkeypatch.setattr(backup_api.subprocess, "run", fake_run)
    monkeypatch.setattr(backup_api, "init_db", fake_init_db)
    monkeypatch.setattr(backup_api, "rotate_epoch", fake_init_db)

    await backup_api.restore_backup("current.sql")

    assert "DROP TABLE IF EXISTS song_tabs CASCADE" not in commands[0]
    assert "DROP TABLE IF EXISTS sync_changes, sync_state" not in commands[0]
    assert "DROP TABLE IF EXISTS sync_mutations" not in commands[0]
    assert "DROP TABLE IF EXISTS alembic_version" not in commands[0]


@pytest.fixture
async def api(tmp_path, monkeypatch):
    monkeypatch.setattr(backup_api.settings, "backup_dir", str(tmp_path))
    main_app.dependency_overrides[require_auth] = lambda: None
    transport = httpx.ASGITransport(app=main_app)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            yield client
    finally:
        main_app.dependency_overrides.pop(require_auth, None)


async def test_other_requests_complete_while_a_backup_runs(api, tmp_path, monkeypatch):
    released = threading.Event()
    released_in_time: list[bool] = []

    def slow_pg_dump(command, **kwargs):
        # Waits until the test has finished another request. If the dump ran
        # on the event loop, that request could not run and this times out.
        released_in_time.append(released.wait(timeout=5))
        (tmp_path / Path(command[-1]).name).write_text("dump")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(backup_api.subprocess, "run", slow_pg_dump)

    backup = asyncio.create_task(api.post("/api/backup/create"))
    listing = await asyncio.wait_for(api.get("/api/backup/list"), timeout=5)
    released.set()
    response = await backup

    assert listing.status_code == 200
    assert response.status_code == 200
    assert released_in_time == [True]


SECRET_STDERR = (
    'pg_dump: error: connection to "postgresql://songbook:hunter2@db:5432/songbook"'
    " failed: FATAL: password authentication failed for user songbook"
)


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", "/api/backup/create"), ("post", "/api/backup/restore?filename=a.sql")],
)
async def test_failure_logs_stderr_but_does_not_return_it(
    api, tmp_path, monkeypatch, caplog, method, path
):
    (tmp_path / "a.sql").write_text("CREATE TABLE public.alembic_version ();\n")

    def failing_run(command, **kwargs):
        return SimpleNamespace(returncode=2, stderr=SECRET_STDERR)

    monkeypatch.setattr(backup_api.subprocess, "run", failing_run)

    response = await api.request(method, path)

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert "server log" in detail
    for leaked in ("hunter2", "postgresql://", "songbook", "FATAL"):
        assert leaked not in response.text
    assert SECRET_STDERR in caplog.text


async def test_restore_reports_an_epoch_it_could_not_write(api, tmp_path, monkeypatch):
    (tmp_path / "a.sql").write_text("CREATE TABLE public.alembic_version ();\n")

    async def fake_init_db():
        pass

    async def failing_rotate_epoch():
        msg = "UPDATE sync_state"
        raise OperationalError(msg, {}, Exception("connection lost"))

    monkeypatch.setattr(
        backup_api.subprocess,
        "run",
        lambda command, **kwargs: SimpleNamespace(returncode=0, stderr=""),
    )
    monkeypatch.setattr(backup_api, "init_db", fake_init_db)
    monkeypatch.setattr(backup_api, "rotate_epoch", failing_rotate_epoch)

    response = await api.post("/api/backup/restore?filename=a.sql")

    assert response.status_code == 500
    assert "python -m app.sync_epoch" in response.json()["detail"]


async def test_restore_drops_stored_push_results_of_a_dump_without_them(
    tmp_path, monkeypatch
):
    # A dump from after the sync feed but before stored push results.
    (tmp_path / "feed.sql").write_text(
        "CREATE TABLE public.song_tabs (id uuid);\n"
        "CREATE TABLE public.sync_changes (seq bigint);\n"
        "CREATE TABLE public.alembic_version (version_num varchar);\n"
    )
    monkeypatch.setattr(backup_api.settings, "backup_dir", str(tmp_path))
    commands: list[list[str]] = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=0, stderr="")

    async def fake_init_db():
        pass

    monkeypatch.setattr(backup_api.subprocess, "run", fake_run)
    monkeypatch.setattr(backup_api, "init_db", fake_init_db)
    monkeypatch.setattr(backup_api, "rotate_epoch", fake_init_db)

    await backup_api.restore_backup("feed.sql")

    assert "DROP TABLE IF EXISTS sync_mutations" in commands[0]
    assert "DROP TABLE IF EXISTS sync_changes, sync_state" not in commands[0]
