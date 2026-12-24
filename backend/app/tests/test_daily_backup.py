import logging
import os
import subprocess
import time
from types import SimpleNamespace

from app import celery_app as tasks


def test_daily_backup_writes_a_dump_and_removes_expired_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(tasks.settings, "backup_dir", str(tmp_path))
    monkeypatch.setattr(tasks.settings, "backup_retention_days", 7)
    expired = tmp_path / "songbook_auto_old.sql"
    expired.write_text("old")
    ten_days_ago = time.time() - 10 * 86400
    os.utime(expired, (ten_days_ago, ten_days_ago))

    def fake_run(command, **kwargs):
        (tmp_path / command[-1].rsplit("/", 1)[-1]).write_text("dump")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(tasks.subprocess, "run", fake_run)

    result = tasks.daily_backup()

    assert result["status"] == "ok"
    assert (tmp_path / result["filename"]).read_text() == "dump"
    assert not expired.exists()


def test_daily_backup_reports_and_logs_an_unexpected_failure(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.setattr(tasks.settings, "backup_dir", str(tmp_path))

    def missing_pg_dump(command, **kwargs):
        msg = "pg_dump"
        raise FileNotFoundError(msg)

    monkeypatch.setattr(tasks.subprocess, "run", missing_pg_dump)

    with caplog.at_level(logging.ERROR, logger=tasks.logger.name):
        result = tasks.daily_backup()

    assert result == {"status": "error", "error": "pg_dump"}
    assert "Auto backup failed" in caplog.text
    assert caplog.records[-1].exc_info is not None


def test_daily_backup_timeout_does_not_reveal_the_database_password(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.setattr(tasks.settings, "backup_dir", str(tmp_path))
    monkeypatch.setattr(
        tasks.settings,
        "database_url_sync",
        "postgresql://songbook:hidden-pw@db/songbook",
    )

    def slow_pg_dump(command, **kwargs):
        assert "hidden-pw" in command[1]
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(tasks.subprocess, "run", slow_pg_dump)

    with caplog.at_level(logging.ERROR, logger=tasks.logger.name):
        result = tasks.daily_backup()

    assert result["status"] == "error"
    assert "took longer than" in result["error"]
    assert "took longer than" in caplog.text
    assert "hidden-pw" not in result["error"] + caplog.text
