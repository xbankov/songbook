"""Song packs: open song collections an instance imports on request.

A pack definition is a small JSON file in the repository that says where the
collection lives, under which terms, and how to parse it. The songs
themselves are never part of the repository: each instance downloads the
archive into its own library when the user asks for it.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

logger = logging.getLogger(__name__)

DEFINITIONS_DIR = Path(__file__).resolve().parent.parent / "pack_definitions"


class PackError(Exception):
    """A pack cannot be loaded, downloaded or imported; shown to the user."""


class PackDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    # Also the tag of every imported song, so it fits the tag name column.
    name: str = Field(min_length=1, max_length=100)
    # Leaves room in song_sources.source_url for the song's file name.
    url: str = Field(max_length=1024)
    format: Literal["zip"]
    parser: Literal["batch"]
    licence: str = Field(min_length=1, max_length=2000)
    size_bytes: int = Field(gt=0)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("name", "licence")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("https://", "http://")) or any(
            char.isspace() for char in value
        ):
            raise ValueError("must be an http or https URL without spaces")
        return value


def load_packs(directory: Path = DEFINITIONS_DIR) -> dict[str, PackDefinition]:
    """Every pack definition in `directory`, by id.

    A broken definition is a mistake in the repository, so it stops the
    command with the file name instead of being skipped.
    """
    packs: dict[str, PackDefinition] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            pack = PackDefinition.model_validate(json.loads(path.read_text("utf-8")))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise PackError(f"Cannot read the pack definition {path.name}: {e}") from e
        except ValidationError as e:
            raise PackError(f"Invalid pack definition {path.name}: {e}") from e
        if pack.id != path.stem:
            raise PackError(
                f"Pack definition {path.name} has the id {pack.id!r}; "
                "the id must match the file name."
            )
        packs[pack.id] = pack
    return packs


def get_pack(pack_id: str, directory: Path = DEFINITIONS_DIR) -> PackDefinition:
    packs = load_packs(directory)
    try:
        return packs[pack_id]
    except KeyError:
        known = ", ".join(packs) or "none"
        raise PackError(
            f"Unknown song pack {pack_id!r} (available: {known})."
        ) from None
