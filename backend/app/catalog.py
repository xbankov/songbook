"""Download and import the song metadata catalog from the command line.

Run inside the backend container::

    python -m app.catalog import

The command downloads the catalog export pinned in this version of Songbook
(resuming an interrupted download) and replaces the catalog in one
transaction. Running it again refreshes the catalog; when anything fails,
the previous catalog stays as it was.

Maintainers build a new catalog release from Wikidata with::

    python -m app.catalog export catalog.csv.gz

and attach the file to a GitHub release, pinned by the size and SHA-256 the
command prints.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from app.database import async_session_factory, engine
from app.services.catalog import (
    CatalogDataset,
    CatalogError,
    download_dataset,
    import_catalog,
    pinned_dataset,
)
from app.services.catalog_export import ExportError, ExportResult, export_catalog

if TYPE_CHECKING:
    from collections.abc import Sequence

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
    export = commands.add_parser(
        "export", help="build a catalog file from Wikidata (for maintainers)"
    )
    export.add_argument("output", type=Path, help="the .csv.gz file to write")
    return parser


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    args = _parser().parse_args(argv)
    out = out or sys.stdout
    if args.command == "export":
        return _export(args.output, out)
    try:
        dataset = pinned_dataset()
        count = asyncio.run(_import(dataset))
    except CatalogError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Imported {count} songs from the song catalog {dataset.version}.", file=out)
    return 0


def _export(output: Path, out: TextIO) -> int:
    try:
        result = export_catalog(output)
    except (ExportError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    _print_export(output, result, out)
    return 0


def _print_export(output: Path, result: ExportResult, out: TextIO) -> None:
    print(f"Wrote {result.rows} songs to {output}.", file=out)
    print(f"size_bytes: {result.size_bytes}", file=out)
    print(f"sha256: {result.sha256}", file=out)
    for reason, count in result.skipped.most_common():
        print(f"skipped {count}: {reason}", file=out)


async def _import(dataset: CatalogDataset) -> int:
    try:
        path = await asyncio.to_thread(download_dataset, dataset)
        async with async_session_factory() as db, db.begin():
            return await import_catalog(db, path)
    finally:
        # The pooled connections belong to this event loop; close them before
        # asyncio.run() closes the loop.
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(main())
