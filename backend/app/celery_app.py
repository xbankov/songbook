import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from celery import Celery

from app.config import settings

logger = logging.getLogger(__name__)

celery_app = Celery(
    "songbook",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    beat_schedule={
        "daily-backup": {
            "task": "app.celery_app.daily_backup",
            "schedule": 86400.0,
        },
    },
)

# Seconds pg_dump may take before the task gives up.
BACKUP_TIME_LIMIT = 120


@celery_app.task
def daily_backup() -> dict[str, str]:
    backup_dir = Path(settings.backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"songbook_auto_{timestamp}.sql"
    filepath = backup_dir / filename
    try:
        url = settings.database_url_sync
        command = ["pg_dump", url, "--clean", "--if-exists", "-f", str(filepath)]
        # Only the configured database URL and a path built here vary.
        result = subprocess.run(  # noqa: S603  fixed argv, no shell
            command,
            capture_output=True,
            text=True,
            timeout=BACKUP_TIME_LIMIT,
            check=False,
        )
        if result.returncode != 0:
            logger.error("Auto backup failed: %s", result.stderr)
            return {"status": "error", "error": result.stderr}
        logger.info("Auto backup created: %s", filepath)

        # Cleanup old backups
        now = datetime.now(UTC).timestamp()
        for path in backup_dir.iterdir():
            if path.is_file() and path.name.endswith(".sql"):
                age_days = (now - path.stat().st_mtime) / 86400
                if age_days > settings.backup_retention_days:
                    path.unlink()
                    logger.info("Removed old backup: %s", path.name)
    except subprocess.TimeoutExpired:
        # The exception text holds the whole command, and with it the database
        # password, so neither it nor its traceback is logged or returned.
        logger.error(  # noqa: TRY400  see above
            "Auto backup failed: pg_dump took longer than %s seconds",
            BACKUP_TIME_LIMIT,
        )
        return {
            "status": "error",
            "error": f"pg_dump took longer than {BACKUP_TIME_LIMIT} seconds",
        }
    except Exception as e:
        # The task boundary: any failure is logged with its traceback and
        # reported in the task result instead of being lost in the worker.
        logger.exception("Auto backup failed")
        return {"status": "error", "error": str(e)}
    return {"status": "ok", "filename": filename}
