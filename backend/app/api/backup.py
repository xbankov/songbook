import asyncio
import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import settings
from app.database import init_db
from app.sync_epoch import rotate_epoch
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/backup", tags=["backup"])


async def _run(command: list[str], time_limit: int) -> subprocess.CompletedProcess[str]:
    """Run a command in a worker thread.

    A dump or restore can take minutes; running it on the event loop would
    stall every other request until it finishes. The time limit goes to
    subprocess.run, which kills the command when it runs too long.
    """
    return await asyncio.to_thread(
        subprocess.run, command, capture_output=True, text=True, timeout=time_limit
    )


@router.post("/create")
async def create_backup() -> dict[str, Any]:
    backup_dir = Path(settings.backup_dir)
    await asyncio.to_thread(backup_dir.mkdir, parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"songbook_backup_{timestamp}.sql"
    filepath = backup_dir / filename

    try:
        # Parse the sync URL to extract components
        url = settings.database_url_sync
        # postgresql://user:pass@host:port/db
        result = await _run(
            ["pg_dump", url, "--clean", "--if-exists", "-f", str(filepath)],
            time_limit=120,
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
            "size": (await asyncio.to_thread(filepath.stat)).st_size,
            "created_at": timestamp,
        }
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="pg_dump not found on server")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="Backup timed out")


def _list_backups() -> list[dict[str, Any]]:
    backup_dir = Path(settings.backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backups = []
    for path in sorted(backup_dir.iterdir(), reverse=True):
        if path.name.endswith(".sql"):
            stat = path.stat()
            backups.append(
                {
                    "filename": path.name,
                    "size": stat.st_size,
                    "created_at": datetime.fromtimestamp(
                        stat.st_mtime, tz=UTC
                    ).isoformat(),
                }
            )
    return backups


@router.get("/list")
async def list_backups() -> list[dict[str, Any]]:
    return await asyncio.to_thread(_list_backups)


def _backup_path(filename: str) -> Path:
    """Path of an existing .sql backup directly inside BACKUP_DIR, or 404.

    The path is built from the directory listing, never from the request, so
    `../`, absolute paths and symlinks out of the directory cannot match.
    """
    backup_dir = Path(settings.backup_dir).resolve()
    names = [path.name for path in backup_dir.iterdir()] if backup_dir.is_dir() else []
    match = next(
        (name for name in names if name == filename and name.endswith(".sql")), None
    )
    if match is None:
        raise HTTPException(status_code=404, detail="Backup not found")
    filepath = (backup_dir / match).resolve()
    if filepath.parent != backup_dir or not filepath.is_file():
        raise HTTPException(status_code=404, detail="Backup not found")
    return filepath


@router.get("/download/{filename}")
async def download_backup(filename: str) -> FileResponse:
    # A dump can be large, so it is streamed from disk rather than read into
    # memory on the event loop.
    filepath = await asyncio.to_thread(_backup_path, filename)
    return FileResponse(
        filepath, media_type="application/octet-stream", filename=filepath.name
    )


async def _dump_has_table(filepath: Path, table: str) -> bool:
    marker = f"CREATE TABLE public.{table}"

    def scan() -> bool:
        with filepath.open(encoding="utf-8", errors="replace") as dump:
            return any(line.startswith(marker) for line in dump)

    # Reading a large dump takes a while; keep it off the event loop.
    return await asyncio.to_thread(scan)


@router.post("/restore")
async def restore_backup(filename: str) -> dict[str, Any]:
    filepath = await asyncio.to_thread(_backup_path, filename)
    try:
        url = settings.database_url_sync
        # One transaction that stops at the first error: a failed restore
        # leaves the database as it was.
        command = ["psql", url, "-v", "ON_ERROR_STOP=1", "--single-transaction"]
        if not await _dump_has_table(filepath, "song_tabs"):
            # A pre-tab dump drops `songs`, which the current `song_tabs` FK
            # depends on. Drop it first; the migration recreates it empty.
            command += ["-c", "DROP TABLE IF EXISTS song_tabs CASCADE"]
        if not await _dump_has_table(filepath, "sync_changes"):
            # A dump from before sync leaves the current feed in place, and
            # the migration below could not create it again. Drop it; the
            # migration recreates it with a row for every restored record.
            command += [
                "-c",
                "DROP TABLE IF EXISTS sync_changes, sync_state",
                "-c",
                "DROP SEQUENCE IF EXISTS sync_changes_seq",
            ]
        if not await _dump_has_table(filepath, "sync_mutations"):
            # Results of pushes the dump does not hold would answer a replay
            # of those pushes without applying them again, and the migration
            # below could not create the table while it is still there.
            command += ["-c", "DROP TABLE IF EXISTS sync_mutations"]
        if not await _dump_has_table(filepath, "alembic_version"):
            # A pre-Alembic dump does not replace alembic_version; drop it so
            # the migration below re-adopts the restored schema (#69).
            command += ["-c", "DROP TABLE IF EXISTS alembic_version"]
        result = await _run([*command, "-f", str(filepath)], time_limit=300)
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
