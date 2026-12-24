import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from app.config import settings
from celery import Celery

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


@celery_app.task
def daily_backup() -> dict[str, str]:
    backup_dir = Path(settings.backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    filename = f"songbook_auto_{timestamp}.sql"
    filepath = backup_dir / filename
    try:
        url = settings.database_url_sync
        result = subprocess.run(
            ["pg_dump", url, "--clean", "--if-exists", "-f", str(filepath)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            logger.error(f"Auto backup failed: {result.stderr}")
            return {"status": "error", "error": result.stderr}
        logger.info(f"Auto backup created: {filepath}")

        # Cleanup old backups
        now = datetime.now(UTC).timestamp()
        for path in backup_dir.iterdir():
            if path.is_file() and path.name.endswith(".sql"):
                age_days = (now - path.stat().st_mtime) / 86400
                if age_days > settings.backup_retention_days:
                    path.unlink()
                    logger.info(f"Removed old backup: {path.name}")
        return {"status": "ok", "filename": filename}
    except Exception as e:
        logger.error(f"Auto backup failed: {e}")
        return {"status": "error", "error": str(e)}
