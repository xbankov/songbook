"""The formatters used by pre-commit must match the versions CI installs.

Different black or isort versions can format the same code differently, so a
commit that passes the local hooks could still fail CI.
"""

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_REQUIREMENTS = REPO_ROOT / "backend" / "requirements-dev.txt"
PRE_COMMIT_CONFIG = REPO_ROOT / ".pre-commit-config.yaml"

# pre-commit repository URL -> package name in requirements-dev.txt
SHARED_TOOLS = {
    "https://github.com/psf/black": "black",
    "https://github.com/pycqa/isort": "isort",
}

PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==(\S+)$")


def dev_pins() -> dict[str, str]:
    pins = {}
    for line in DEV_REQUIREMENTS.read_text().splitlines():
        match = PIN.match(line.split("#", 1)[0].strip())
        if match:
            pins[match.group(1).lower()] = match.group(2)
    return pins


def pre_commit_revs() -> dict[str, str]:
    config = yaml.safe_load(PRE_COMMIT_CONFIG.read_text())
    return {repo["repo"].lower(): str(repo["rev"]) for repo in config["repos"]}


def test_every_dev_requirement_is_pinned():
    lines = [
        line.split("#", 1)[0].strip()
        for line in DEV_REQUIREMENTS.read_text().splitlines()
    ]
    requirements = [line for line in lines if line and not line.startswith("-r ")]
    assert requirements
    unpinned = [line for line in requirements if not PIN.match(line)]
    assert unpinned == []


def test_pre_commit_uses_the_pinned_formatter_versions():
    pins = dev_pins()
    revs = pre_commit_revs()
    for repo, package in SHARED_TOOLS.items():
        assert repo in revs, f"{repo} is missing from .pre-commit-config.yaml"
        assert package in pins, f"{package} is not pinned in requirements-dev.txt"
        assert revs[repo].lstrip("v") == pins[package], (
            f"pre-commit runs {package} {revs[repo]}, "
            f"requirements-dev.txt pins {pins[package]}"
        )
