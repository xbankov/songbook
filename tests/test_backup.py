"""Backups against the running Compose stack.

These need the Postgres client tools inside the backend image, which unit
tests cannot see, so a missing or mismatched client only shows up here.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest
import requests

API = "http://localhost:8000/api"
REPO_ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose", "-f", str(REPO_ROOT / "docker-compose.yml")]
SERVER_MAJOR = 16


def _env_file() -> dict[str, str]:
    """Read the .env that Compose started the stack with."""
    values = {}
    for line in (REPO_ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
    return values


@pytest.fixture(scope="module")
def auth_headers() -> dict[str, str]:
    env = _env_file()
    response = requests.post(
        f"{API}/auth/login",
        json={"username": env["AUTH_USERNAME"], "password": env["AUTH_PASSWORD"]},
        timeout=10,
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _exec(service: str, *command: str) -> str:
    result = subprocess.run(
        [*COMPOSE, "exec", "-T", service, *command],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("service", ["backend", "celery_worker"])
@pytest.mark.parametrize("tool", ["pg_dump", "psql"])
def test_postgres_client_matches_server(service: str, tool: str):
    output = _exec(service, tool, "--version")
    match = re.search(r"\(PostgreSQL\) (\d+)", output)
    assert match, output
    # The client must match the server exactly: an older pg_dump refuses to
    # dump the server, and a newer one writes settings the server rejects on
    # restore.
    assert int(match.group(1)) == SERVER_MAJOR, output


def test_backup_create_and_restore(auth_headers: dict[str, str]):
    created = requests.post(f"{API}/backup/create", headers=auth_headers, timeout=180)
    assert created.status_code == 200, created.text
    backup = created.json()
    assert backup["size"] > 0
    # The backup file stays in /backups: the API has no delete endpoint, and
    # CI throws the volume away after the run.

    listed = requests.get(f"{API}/backup/list", headers=auth_headers, timeout=10)
    assert listed.status_code == 200, listed.text
    assert backup["filename"] in [item["filename"] for item in listed.json()]

    # The CI database is thrown away after the run, so restoring is safe.
    restored = requests.post(
        f"{API}/backup/restore",
        params={"filename": backup["filename"]},
        headers=auth_headers,
        timeout=330,
    )
    assert restored.status_code == 200, restored.text

    health = requests.get(f"{API}/health", timeout=10)
    assert health.status_code == 200


def test_daily_backup_in_worker():
    output = _exec(
        "celery_worker",
        "python",
        "-c",
        "import json; from app.celery_app import daily_backup; "
        "print(json.dumps(daily_backup()))",
    )
    result = json.loads(output.strip().splitlines()[-1])
    assert result["status"] == "ok", result
