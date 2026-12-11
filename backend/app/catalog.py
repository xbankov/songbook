"""Download and import the song metadata catalog from the command line.

Run inside the backend container::

    python -m app.catalog import

The command downloads the catalog export pinned in this version of Songbook
(resuming an interrupted download) and replaces the catalog in one
transaction. Running it again refreshes the catalog; when anything fails,
the previous catalog stays as it was.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from typing import TextIO

from app.database import async_session_factory, engine
from app.services.catalog import (
    CatalogDataset,
    CatalogError,
    download_dataset,
    import_catalog,
    pinned_dataset,
)

logger = logging.getLogger(__name__)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.catalog",
        description="Import the open song metadata catalog.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "import", help="download the pinned catalog and replace the current one"
    )
    return parser


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    _parser().parse_args(argv)
    out = out or sys.stdout
    try:
        dataset = pinned_dataset()
        count = asyncio.run(_import(dataset))
    except CatalogError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Imported {count} songs from the song catalog {dataset.version}.", file=out)
    return 0


async def _import(dataset: CatalogDataset) -> int:
    try:
        path = await asyncio.to_thread(download_dataset, dataset)
        async with async_session_factory() as db:
            async with db.begin():
                return await import_catalog(db, path)
    finally:
        # The pooled connections belong to this event loop; close them before
        # asyncio.run() closes the loop.
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(main())
