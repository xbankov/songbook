import asyncio
import logging
import os
import subprocess
from datetime import UTC, datetime
from typing import Any

from app.config import settings
from app.database import init_db
from app.sync_epoch import rotate_epoch
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/backup", tags=["backup"])


async def _run(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """Run a command in a worker thread.

    A dump or restore can take minutes; running it on the event loop would
    stall every other request until it finishes.
    """
    return await asyncio.to_thread(
        subprocess.run, command, capture_output=True, text=True, timeout=timeout
    )


@router.post("/create")
async def create_backup() -> dict[str, Any]:
    os.makedirs(settings.backup_dir, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"songbook_backup_{timestamp}.sql"
    filepath = os.path.join(settings.backup_dir, filename)

    try:
        # Parse the sync URL to extract components
        url = settings.database_url_sync
        # postgresql://user:pass@host:port/db
        result = await _run(
            ["pg_dump", url, "--clean", "--if-exists", "-f", filepath], timeout=120
        )
        if result.returncode != 0:
            # stderr can name the database URL, user and server paths, so it
            # goes only to the log.
            logger.error(
                "pg_dump failed with exit code %s: %s",
                result.returncode,
                result.stderr,
            )
            raise HTTPException(
                status_code=500,
                detail="Backup failed. See the server log for details.",
            )
        logger.info(f"Backup created: {filepath}")
        return {
            "filename": filename,
            "size": os.path.getsize(filepath),
            "created_at": timestamp,
        }
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="pg_dump not found on server")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="Backup timed out")


@router.get("/list")
async def list_backups() -> list[dict[str, Any]]:
    os.makedirs(settings.backup_dir, exist_ok=True)
    backups = []
    for f in sorted(os.listdir(settings.backup_dir), reverse=True):
        if f.endswith(".sql"):
            path = os.path.join(settings.backup_dir, f)
            backups.append(
                {
                    "filename": f,
                    "size": os.path.getsize(path),
                    "created_at": datetime.fromtimestamp(
                        os.path.getmtime(path), tz=UTC
                    ).isoformat(),
                }
            )
    return backups


def _backup_path(filename: str) -> str:
    """Path of an existing .sql backup directly inside BACKUP_DIR, or 404.

    The path is built from the directory listing, never from the request, so
    `../`, absolute paths and symlinks out of the directory cannot match.
    """
    backup_dir = os.path.realpath(settings.backup_dir)
    names = os.listdir(backup_dir) if os.path.isdir(backup_dir) else []
    match = next(
        (name for name in names if name == filename and name.endswith(".sql")), None
    )
    if match is None:
        raise HTTPException(status_code=404, detail="Backup not found")
    filepath = os.path.realpath(os.path.join(backup_dir, match))
    if os.path.dirname(filepath) != backup_dir or not os.path.isfile(filepath):
        raise HTTPException(status_code=404, detail="Backup not found")
    return filepath


@router.get("/download/{filename}")
async def download_backup(filename: str) -> Response:
    filepath = _backup_path(filename)
    with open(filepath, "rb") as f:
        content = f.read()
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _dump_has_table(filepath: str, table: str) -> bool:
    marker = f"CREATE TABLE public.{table}"
    with open(filepath, encoding="utf-8", errors="replace") as dump:
        return any(line.startswith(marker) for line in dump)


def _dump_has_alembic_version(filepath: str) -> bool:
    return _dump_has_table(filepath, "alembic_version")


@router.post("/restore")
async def restore_backup(filename: str) -> dict[str, Any]:
    filepath = _backup_path(filename)
    try:
        url = settings.database_url_sync
        # One transaction that stops at the first error: a failed restore
        # leaves the database as it was.
        command = ["psql", url, "-v", "ON_ERROR_STOP=1", "--single-transaction"]
        if not _dump_has_table(filepath, "song_tabs"):
            # A pre-tab dump drops `songs`, which the current `song_tabs` FK
            # depends on. Drop it first; the migration recreates it empty.
            command += ["-c", "DROP TABLE IF EXISTS song_tabs CASCADE"]
        if not _dump_has_table(filepath, "sync_changes"):
            # A dump from before sync leaves the current feed in place, and
            # the migration below could not create it again. Drop it; the
            # migration recreates it with a row for every restored record.
            command += [
                "-c",
                "DROP TABLE IF EXISTS sync_changes, sync_state",
                "-c",
                "DROP SEQUENCE IF EXISTS sync_changes_seq",
            ]
        if not _dump_has_table(filepath, "sync_mutations"):
            # Results of pushes the dump does not hold would answer a replay
            # of those pushes without applying them again, and the migration
            # below could not create the table while it is still there.
            command += ["-c", "DROP TABLE IF EXISTS sync_mutations"]
        if not _dump_has_alembic_version(filepath):
            # A pre-Alembic dump does not replace alembic_version; drop it so
            # the migration below re-adopts the restored schema (#69).
            command += ["-c", "DROP TABLE IF EXISTS alembic_version"]
        result = await _run(command + ["-f", filepath], timeout=300)
        if result.returncode != 0:
            # stderr can name the database URL, user and server paths, so it
            # goes only to the log.
            logger.error(
                "psql restore of %s failed with exit code %s: %s",
                filename,
                result.returncode,
                result.stderr,
            )
            raise HTTPException(
                status_code=500,
                detail="Restore failed; the database was not changed. "
                "See the server log for details.",
            )
        # Bring an older backup's schema up to the current revision.
        await init_db()
        try:
            await rotate_epoch()
        except SQLAlchemyError:
            logger.exception(
                "Restored %s, but could not write a new sync epoch", filename
            )
            raise HTTPException(
                status_code=500,
                detail="The backup was restored, but sync clients were not told "
                "to start over. Run `python -m app.sync_epoch` in the backend "
                "container.",
            )
        return {"status": "ok", "message": f"Restored from {filename}"}
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="psql not found on server")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="Restore timed out")
