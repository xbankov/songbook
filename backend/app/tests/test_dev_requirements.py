"""The formatters and linters in pre-commit must match the versions CI installs.

Different black, isort, ruff or Prettier versions can judge the same code
differently, so a commit that passes the local hooks could still fail CI.
"""

import json
import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_REQUIREMENTS = REPO_ROOT / "backend" / "requirements-dev.txt"
PRE_COMMIT_CONFIG = REPO_ROOT / ".pre-commit-config.yaml"
FRONTEND_PACKAGE = REPO_ROOT / "frontend" / "package.json"

# pre-commit repository URL -> package name in requirements-dev.txt
SHARED_TOOLS = {
    "https://github.com/psf/black": "black",
    "https://github.com/pycqa/isort": "isort",
    "https://github.com/astral-sh/ruff-pre-commit": "ruff",
}

PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==(\S+)$")


def dev_pins() -> dict[str, str]:
    pins = {}
    for line in DEV_REQUIREMENTS.read_text().splitlines():
        match = PIN.match(line.split("#", 1)[0].strip())
        if match:
            pins[match.group(1).lower()] = match.group(2)
    return pins


def pre_commit_config() -> dict:
    return yaml.safe_load(PRE_COMMIT_CONFIG.read_text())


def pre_commit_revs() -> dict[str, str]:
    # Local hooks have no rev; their versions are checked separately.
    return {
        repo["repo"].lower(): str(repo["rev"])
        for repo in pre_commit_config()["repos"]
        if repo["repo"] != "local"
    }


def local_hook(hook_id: str) -> dict:
    for repo in pre_commit_config()["repos"]:
        if repo["repo"] != "local":
            continue
        for hook in repo["hooks"]:
            if hook["id"] == hook_id:
                return hook
    msg = f"local hook {hook_id} is missing from .pre-commit-config.yaml"
    raise AssertionError(msg)


def test_every_dev_requirement_is_pinned():
    lines = [
        line.split("#", 1)[0].strip()
        for line in DEV_REQUIREMENTS.read_text().splitlines()
    ]
    requirements = [line for line in lines if line and not line.startswith("-r ")]
    assert requirements
    unpinned = [line for line in requirements if not PIN.match(line)]
    assert unpinned == []


def test_pre_commit_uses_the_pinned_tool_versions():
    pins = dev_pins()
    revs = pre_commit_revs()
    for repo, package in SHARED_TOOLS.items():
        assert repo in revs, f"{repo} is missing from .pre-commit-config.yaml"
        assert package in pins, f"{package} is not pinned in requirements-dev.txt"
        assert revs[repo].lstrip("v") == pins[package], (
            f"pre-commit runs {package} {revs[repo]}, "
            f"requirements-dev.txt pins {pins[package]}"
        )


def test_pre_commit_uses_the_pinned_prettier_version():
    package = json.loads(FRONTEND_PACKAGE.read_text())
    pinned = package["devDependencies"]["prettier"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", pinned), (
        f"frontend/package.json must pin an exact Prettier version, not {pinned}"
    )
    assert local_hook("prettier")["additional_dependencies"] == [f"prettier@{pinned}"]
