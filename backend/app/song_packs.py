"""Download, preview and import song packs from the command line.

Run inside the backend container, for example::

    python -m app.song_packs list
    python -m app.song_packs dry-run <id>
    python -m app.song_packs import <id> --select 0,2,5

The import always runs the dry run first and saves everything in one
transaction, so a failure leaves the library unchanged.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import TYPE_CHECKING, Any, TextIO

from app.database import async_session_factory, engine
from app.services.batch_import import BatchEntry, BatchImportError, parse_selection
from app.services.song_packs import (
    PackDefinition,
    PackError,
    download_pack,
    get_pack,
    import_pack,
    load_packs,
    preview_pack,
)

if TYPE_CHECKING:
    from collections.abc import Coroutine, Iterable, Sequence

logger = logging.getLogger(__name__)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.song_packs", description="Import open song packs."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list the available packs")
    dry_run = commands.add_parser(
        "dry-run", help="download a pack and show what an import would do"
    )
    dry_run.add_argument("pack")
    run = commands.add_parser("import", help="download a pack and import it")
    run.add_argument("pack")
    run.add_argument(
        "--select",
        help="comma-separated entry numbers from the dry run (default: all)",
    )
    run.add_argument(
        "--include-duplicates",
        action="store_true",
        help="also import songs whose title and artist are already present",
    )
    return parser


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    args = _parser().parse_args(argv)
    out = out or sys.stdout
    try:
        if args.command == "list":
            _print_packs(load_packs().values(), out)
            return 0
        pack = get_pack(args.pack)
        if args.command == "dry-run":
            asyncio.run(_closing_engine(_dry_run(pack, out)))
        else:
            asyncio.run(
                _closing_engine(
                    _import(
                        pack,
                        args.select,
                        out,
                        include_duplicates=args.include_duplicates,
                    )
                )
            )
    except (PackError, BatchImportError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


async def _closing_engine(command: Coroutine[Any, Any, None]) -> None:
    # The pooled connections belong to this event loop; close them before
    # asyncio.run() closes the loop.
    try:
        await command
    finally:
        await engine.dispose()


def _print_packs(packs: Iterable[PackDefinition], out: TextIO) -> None:
    packs = list(packs)
    if not packs:
        print("No song packs are defined.", file=out)
    for pack in packs:
        size = pack.size_bytes / (1024 * 1024)
        print(f"{pack.id}: {pack.name} ({size:.1f} MB)", file=out)
        print(f"  {pack.url}", file=out)
        print(f"  Licence: {pack.licence}", file=out)


async def _dry_run(pack: PackDefinition, out: TextIO) -> None:
    archive = await asyncio.to_thread(download_pack, pack)
    async with async_session_factory() as db:
        entries = await preview_pack(db, archive)
    for entry in entries:
        print(_describe(entry), file=out)
    _print_counts(entries, out)


async def _import(
    pack: PackDefinition, select: str | None, out: TextIO, *, include_duplicates: bool
) -> None:
    archive = await asyncio.to_thread(download_pack, pack)
    async with async_session_factory() as db, db.begin():
        entries = await preview_pack(db, archive)
        chosen = parse_selection(select, len(entries))
        result = await import_pack(
            db, pack, entries, chosen, include_duplicates=include_duplicates
        )
    for entry, reason in result.skipped:
        print(f"skipped {entry.index} {entry.filename}: {reason}", file=out)
    print(
        f"Imported {len(result.imported)} songs from {pack.name}; "
        f"skipped {len(result.skipped)}.",
        file=out,
    )


def _describe(entry: BatchEntry) -> str:
    line = f"{entry.index:>5}  {entry.filename}: "
    if entry.error:
        return line + f"FAILED: {entry.error}"
    line += f"{entry.title} - {entry.artist}"
    return line + ("  [duplicate]" if entry.duplicate else "")


def _print_counts(entries: list[BatchEntry], out: TextIO) -> None:
    failed = sum(1 for entry in entries if entry.error)
    duplicates = sum(1 for entry in entries if entry.duplicate)
    print(
        f"{len(entries)} files: {len(entries) - failed - duplicates} new songs, "
        f"{duplicates} duplicates, {failed} failed to parse. Nothing was saved.",
        file=out,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.exit(main())
