"""Alembic migration tests (#69).

The database tests need a disposable PostgreSQL database; set
MIGRATION_TEST_DATABASE_URL (asyncpg URL) to run them. Every test drops and
recreates the public schema, so never point it at a real database.
"""

import asyncio
import os
import warnings
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, pool, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.database import Base
from app.migrate import (
    BASELINE_COLUMNS,
    BASELINE_REVISION,
    BaselineMismatchError,
    alembic_config,
    check_baseline,
    upgrade_database,
)

DATABASE_URL = os.environ.get("MIGRATION_TEST_DATABASE_URL")
needs_postgres = pytest.mark.skipif(
    not DATABASE_URL, reason="MIGRATION_TEST_DATABASE_URL is not set"
)


def _run(sync_fn):
    """Run ``sync_fn(connection)`` on a fresh connection and commit."""

    async def go():
        engine = create_async_engine(DATABASE_URL, poolclass=pool.NullPool)
        try:
            async with engine.begin() as connection:
                return await connection.run_sync(sync_fn)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def _reset_schema(connection) -> None:
    connection.execute(text("DROP SCHEMA public CASCADE"))
    connection.execute(text("CREATE SCHEMA public"))


def _tables(connection) -> set[str]:
    return set(
        connection.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
    )


def _current_revision(connection) -> str | None:
    return MigrationContext.configure(connection).get_current_revision()


def _head() -> str:
    return ScriptDirectory.from_config(alembic_config(DATABASE_URL)).get_current_head()


@pytest.fixture
def clean_db():
    _run(_reset_schema)
    yield
    _run(_reset_schema)


def test_migrations_form_one_chain():
    # Two branches can each add the same next revision and pass on their own.
    # Once both are merged, Alembic finds two heads and the API cannot start.
    script = ScriptDirectory.from_config(alembic_config())
    with warnings.catch_warnings():
        # Alembic only warns about a revision id that is used twice.
        warnings.simplefilter("error")
        assert len(script.get_heads()) == 1


def test_check_baseline_accepts_full_schema_with_extra_columns():
    existing = {table: set(cols) for table, cols in BASELINE_COLUMNS.items()}
    existing["songs"].add("extra")
    check_baseline(existing)


def test_check_baseline_rejects_missing_table_and_column():
    existing = {table: set(cols) for table, cols in BASELINE_COLUMNS.items()}
    del existing["tags"]
    existing["songs"].discard("capo")
    with pytest.raises(BaselineMismatchError) as error:
        check_baseline(existing)
    assert "missing table tags" in str(error.value)
    assert "songs is missing capo" in str(error.value)


@needs_postgres
def test_upgrade_creates_schema_matching_models(clean_db):
    upgrade_database(DATABASE_URL)

    assert _run(_current_revision) == _head()
    assert set(BASELINE_COLUMNS) <= _run(_tables)

    def diff(connection):
        return compare_metadata(MigrationContext.configure(connection), Base.metadata)

    # The models and the migrations must describe the same schema.
    assert _run(diff) == []


@needs_postgres
def test_downgrade_base_removes_schema(clean_db):
    upgrade_database(DATABASE_URL)
    command.downgrade(alembic_config(DATABASE_URL), "base")

    assert _run(_tables) == {"alembic_version"}
    assert _run(_current_revision) is None


@needs_postgres
def test_existing_init_db_database_is_adopted_without_data_loss(clean_db):
    song_id = uuid4()
    create_unversioned_baseline()

    def insert_song(connection):
        connection.execute(
            text(
                "INSERT INTO songs (id, title, artist, capo, body, metadata, "
                "version, created_at, updated_at) VALUES (:id, 'Kept', 'Me', 0, "
                "'[G]la', '{}', 1, now(), now())"
            ),
            {"id": song_id},
        )

    _run(insert_song)
    assert "alembic_version" not in _run(_tables)

    upgrade_database(DATABASE_URL)

    assert _run(_current_revision) == _head()

    def titles(connection):
        return list(connection.execute(text("SELECT title FROM songs")).scalars())

    assert _run(titles) == ["Kept"]


@needs_postgres
def test_mismatched_unversioned_database_is_left_untouched(clean_db):
    def partial_schema(connection):
        connection.execute(text("CREATE TABLE songs (id uuid PRIMARY KEY)"))

    _run(partial_schema)

    with pytest.raises(BaselineMismatchError):
        upgrade_database(DATABASE_URL)

    assert _run(_tables) == {"songs"}


def create_unversioned_baseline() -> None:
    """Create the baseline schema as an old init_db() left it: no alembic_version."""
    command.upgrade(alembic_config(DATABASE_URL), BASELINE_REVISION)
    _run(lambda connection: connection.execute(text("DROP TABLE alembic_version")))


def test_alembic_config_keeps_percent_escapes_in_url():
    url = "postgresql+asyncpg://songbook:p%40ss%25word@db:5432/songbook"

    assert alembic_config(url).get_main_option("sqlalchemy.url") == url


@needs_postgres
def test_concurrent_migrations_are_serialised(clean_db):
    create_unversioned_baseline()

    with ThreadPoolExecutor(max_workers=3) as pool_:
        futures = [pool_.submit(upgrade_database, DATABASE_URL) for _ in range(3)]
        for future in futures:
            future.result()

    assert _run(_current_revision) == _head()


@needs_postgres
def test_song_tab_cascade_on_song_delete(clean_db):
    upgrade_database(DATABASE_URL)
    song_id = uuid4()
    tab_id = uuid4()

    def scenario(connection):
        connection.execute(
            text(
                "INSERT INTO songs (id, title, artist, capo, body, metadata, "
                "version, created_at, updated_at) VALUES (:song_id, 'Song', "
                "'Artist', 0, '[G]la', '{}'::jsonb, 1, now(), now())"
            ),
            {"song_id": song_id},
        )
        connection.execute(
            text(
                "INSERT INTO song_tabs (id, song_id, filename, format, size, "
                "checksum, content, is_default, created_at) VALUES "
                "(:tab_id, :song_id, 'riff.gp5', 'gp5', 7, 'checksum', "
                ":content, true, now())"
            ),
            {"tab_id": tab_id, "song_id": song_id, "content": b"GP5data"},
        )
        connection.execute(
            text("DELETE FROM songs WHERE id = :song_id"), {"song_id": song_id}
        )
        return connection.execute(
            text("SELECT count(*) FROM song_tabs WHERE song_id = :song_id"),
            {"song_id": song_id},
        ).scalar()

    assert _run(scenario) == 0


@needs_postgres
def test_entry_capo_migration_keeps_entries_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0004")
    ids = {"song_id": uuid4(), "book_id": uuid4(), "entry_id": uuid4()}

    def insert_entry(connection):
        connection.execute(
            text(
                "INSERT INTO songs (id, title, artist, capo, body, metadata, "
                "version, created_at, updated_at) VALUES (:song_id, 'Song', "
                "'Artist', 3, '[G]la', '{}'::jsonb, 1, now(), now())"
            ),
            ids,
        )
        connection.execute(
            text(
                "INSERT INTO songbooks (id, name, description, created_at, "
                "updated_at) VALUES (:book_id, 'Book', '', now(), now())"
            ),
            ids,
        )
        connection.execute(
            text(
                "INSERT INTO songbook_entries (id, songbook_id, song_id, "
                "sort_order, transpose, double_column) VALUES (:entry_id, "
                ":book_id, :song_id, 0, 2, 1)"
            ),
            ids,
        )

    def read_entry(connection):
        return (
            connection.execute(
                text("SELECT * FROM songbook_entries WHERE id = :entry_id"), ids
            )
            .one()
            ._asdict()
        )

    _run(insert_entry)
    command.upgrade(config, "head")

    upgraded = _run(read_entry)
    # Existing entries follow the song's capo, so they render as before.
    assert upgraded["capo"] is None
    assert (upgraded["transpose"], upgraded["double_column"]) == (2, 1)

    command.downgrade(config, "0004")

    downgraded = _run(read_entry)
    assert "capo" not in downgraded
    assert (downgraded["transpose"], downgraded["double_column"]) == (2, 1)


@needs_postgres
def test_print_settings_migration_keeps_songbooks_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0005")
    ids = {"book_id": uuid4()}

    def insert_songbook(connection):
        connection.execute(
            text(
                "INSERT INTO songbooks (id, name, description, author, "
                "created_at, updated_at) VALUES (:book_id, 'Book', 'About', "
                "'Jane', now(), now())"
            ),
            ids,
        )

    def read_songbook(connection):
        return (
            connection.execute(text("SELECT * FROM songbooks WHERE id = :book_id"), ids)
            .one()
            ._asdict()
        )

    _run(insert_songbook)
    command.upgrade(config, "head")

    upgraded = _run(read_songbook)
    # Existing songbooks follow the global settings, so they print as before.
    assert upgraded["print_settings"] is None
    assert (upgraded["name"], upgraded["author"]) == ("Book", "Jane")

    command.downgrade(config, "0005")

    downgraded = _run(read_songbook)
    assert "print_settings" not in downgraded
    assert (downgraded["name"], downgraded["author"]) == ("Book", "Jane")


@needs_postgres
def test_sync_migration_backfills_the_feed_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0006")
    ids = {"song_id": uuid4(), "book_id": uuid4()}

    def insert_records(connection):
        connection.execute(
            text(
                "INSERT INTO songs (id, title, artist, capo, body, metadata, "
                "version, created_at, updated_at) VALUES (:song_id, 'Song', "
                "'Artist', 0, '[G]la', '{}'::jsonb, 1, now(), now())"
            ),
            ids,
        )
        connection.execute(
            text(
                "INSERT INTO songbooks (id, name, description, created_at, "
                "updated_at) VALUES (:book_id, 'Book', '', now(), now())"
            ),
            ids,
        )

    def read_feed(connection):
        changes = connection.execute(
            text(
                "SELECT entity_type, entity_id, seq, deleted FROM sync_changes "
                "ORDER BY seq"
            )
        ).all()
        epochs = connection.execute(text("SELECT epoch FROM sync_state")).all()
        return changes, epochs

    def count_records(connection):
        return connection.execute(
            text(
                "SELECT (SELECT count(*) FROM songs), (SELECT count(*) FROM songbooks)"
            )
        ).one()

    _run(insert_records)
    command.upgrade(config, "head")

    changes, epochs = _run(read_feed)
    # The first pull after the upgrade returns the whole library, songs first.
    assert [(row.entity_type, row.entity_id) for row in changes] == [
        ("song", ids["song_id"]),
        ("songbook", ids["book_id"]),
    ]
    assert [row.seq for row in changes] == [1, 2]
    assert not any(row.deleted for row in changes)
    assert len(epochs) == 1

    command.downgrade(config, "0006")

    assert {"sync_changes", "sync_state"}.isdisjoint(_run(_tables))
    assert tuple(_run(count_records)) == (1, 1)
    # Upgrading again works, so the downgrade also removed the sequence.
    command.upgrade(config, "head")


@needs_postgres
def test_soft_delete_migration_keeps_records_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0007")
    songs = {"kept": uuid4(), "deleted": uuid4()}
    # "deleted_book" is deleted itself; the others are named after their song.
    books = {"with_kept": uuid4(), "with_deleted": uuid4(), "deleted_book": uuid4()}
    entries = [("with_kept", "kept"), ("with_deleted", "deleted")]

    def insert_records(connection):
        for song_id in songs.values():
            connection.execute(
                text(
                    "INSERT INTO songs (id, title, artist, capo, body, metadata, "
                    "version, created_at, updated_at) VALUES (:id, 'Song', "
                    "'Artist', 0, '[G]la', '{}'::jsonb, 1, now(), now())"
                ),
                {"id": song_id},
            )
        for book_id in books.values():
            connection.execute(
                text(
                    "INSERT INTO songbooks (id, name, description, created_at, "
                    "updated_at) VALUES (:id, 'Book', '', now(), now())"
                ),
                {"id": book_id},
            )
        for book, song in entries:
            connection.execute(
                text(
                    "INSERT INTO songbook_entries (id, songbook_id, song_id, "
                    "sort_order, transpose, double_column) VALUES (:id, "
                    ":book_id, :song_id, 0, 0, 0)"
                ),
                {"id": uuid4(), "book_id": books[book], "song_id": songs[song]},
            )

    def delete_records(connection):
        for table, entity_id in (
            ("songs", songs["deleted"]),
            ("songbooks", books["deleted_book"]),
        ):
            read = f"SELECT deleted_at FROM {table}"  # noqa: S608  fixed names
            dates = connection.execute(text(read))
            assert set(dates.scalars()) == {None}
            delete = (
                f"UPDATE {table} SET deleted_at = now() "  # noqa: S608  fixed names
                "WHERE id = :id"
            )
            connection.execute(text(delete), {"id": entity_id})
            connection.execute(
                text("UPDATE sync_changes SET deleted = true WHERE entity_id = :id"),
                {"id": entity_id},
            )
        return connection.execute(text("SELECT max(seq) FROM sync_changes")).scalar()

    def read_records(connection):
        rows = {}
        for table in ("songs", "songbooks"):
            query = f"SELECT * FROM {table}"  # noqa: S608  fixed names
            rows[table] = connection.execute(text(query)).mappings().all()
        changes = connection.execute(
            text("SELECT entity_id, seq, deleted FROM sync_changes ORDER BY seq")
        ).all()
        return rows, changes

    _run(insert_records)
    # 0008 fills the feed with the existing records.
    command.upgrade(config, "0009")
    cursor = _run(delete_records)

    command.downgrade(config, "0008")

    rows, changes = _run(read_records)
    # No data is lost: the deleted records are back, and the feed says so.
    assert {row["id"] for row in rows["songs"]} == set(songs.values())
    assert {row["id"] for row in rows["songbooks"]} == set(books.values())
    assert all("deleted_at" not in row for table in rows.values() for row in table)
    assert not any(change.deleted for change in changes)
    # A client that synced before the downgrade pulls the restored song first,
    # then the restored songbook and the one whose entry is visible again.
    pulled = [change.entity_id for change in changes if change.seq > cursor]
    assert pulled[0] == songs["deleted"]
    assert len(pulled) == 3
    assert set(pulled[1:]) == {books["with_deleted"], books["deleted_book"]}


@needs_postgres
def test_subtitle_migration_keeps_songbooks_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0009")
    ids = {"book_id": uuid4()}

    def insert_songbook(connection):
        connection.execute(
            text(
                "INSERT INTO songbooks (id, name, description, author, "
                "created_at, updated_at) VALUES (:book_id, 'Book', 'About', "
                "'Jane', now(), now())"
            ),
            ids,
        )

    def read_songbook(connection):
        return (
            connection.execute(text("SELECT * FROM songbooks WHERE id = :book_id"), ids)
            .one()
            ._asdict()
        )

    _run(insert_songbook)
    command.upgrade(config, "0010")

    upgraded = _run(read_songbook)
    assert upgraded["subtitle"] is None
    assert (upgraded["name"], upgraded["author"]) == ("Book", "Jane")

    command.downgrade(config, "0009")

    downgraded = _run(read_songbook)
    assert "subtitle" not in downgraded
    assert (downgraded["name"], downgraded["author"]) == ("Book", "Jane")


@needs_postgres
def test_cover_image_migration_keeps_songbooks_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0010")
    ids = {"book_id": uuid4()}

    def insert_songbook(connection):
        connection.execute(
            text(
                "INSERT INTO songbooks (id, name, subtitle, created_at, "
                "updated_at) VALUES (:book_id, 'Book', 'Sub', now(), now())"
            ),
            ids,
        )

    def read_songbook(connection):
        return (
            connection.execute(text("SELECT * FROM songbooks WHERE id = :book_id"), ids)
            .one()
            ._asdict()
        )

    _run(insert_songbook)
    command.upgrade(config, "0011")

    upgraded = _run(read_songbook)
    assert upgraded["cover_image"] is None
    assert upgraded["cover_image_type"] is None
    assert (upgraded["name"], upgraded["subtitle"]) == ("Book", "Sub")

    command.downgrade(config, "0010")

    downgraded = _run(read_songbook)
    assert {"cover_image", "cover_image_type"}.isdisjoint(downgraded)
    assert (downgraded["name"], downgraded["subtitle"]) == ("Book", "Sub")


@needs_postgres
def test_sync_mutations_migration_adds_an_empty_table_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0011")
    song_id = uuid4()

    def insert_song(connection):
        connection.execute(
            text(
                "INSERT INTO songs (id, title, artist, capo, body, metadata, "
                "version, created_at, updated_at) VALUES (:song_id, 'Song', "
                "'Artist', 0, '[G]la', '{}'::jsonb, 1, now(), now())"
            ),
            {"song_id": song_id},
        )

    def count(connection, table: str) -> int:
        query = f"SELECT count(*) FROM {table}"  # noqa: S608  fixed names
        return connection.execute(text(query)).scalar_one()

    _run(insert_song)
    command.upgrade(config, "0012")

    assert _run(lambda connection: count(connection, "sync_mutations")) == 0

    command.downgrade(config, "0011")

    assert "sync_mutations" not in _run(_tables)
    assert _run(lambda connection: count(connection, "songs")) == 1


@needs_postgres
def test_catalog_key_migration_fills_keys_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0012")

    def insert_songs(connection):
        connection.execute(
            text(
                "INSERT INTO catalog_songs (wikidata_id, title, artist, genres) "
                "VALUES ('Q1', 'Hey, Jude!', 'Beatles; Paul McCartney', '{}'), "
                "('Q2', 'Café', NULL, '{rock}')"
            )
        )

    def read_songs(connection):
        rows = connection.execute(
            text("SELECT * FROM catalog_songs ORDER BY wikidata_id")
        )
        return [row._asdict() for row in rows]

    _run(insert_songs)
    command.upgrade(config, "0013")

    upgraded = _run(read_songs)
    assert [(r["title_key"], r["artist_keys"]) for r in upgraded] == [
        ("hey jude", ["beatles", "paul mccartney", "beatles paul mccartney"]),
        ("cafe", []),
    ]
    assert [r["title"] for r in upgraded] == ["Hey, Jude!", "Café"]

    command.downgrade(config, "0012")

    downgraded = _run(read_songs)
    assert {"title_key", "artist_keys"}.isdisjoint(downgraded[0])
    assert [(r["title"], r["genres"]) for r in downgraded] == [
        ("Hey, Jude!", []),
        ("Café", ["rock"]),
    ]


@needs_postgres
def test_catalog_genre_index_migration_keeps_songs_and_downgrades(clean_db):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0013")

    def insert_song(connection):
        connection.execute(
            text(
                "INSERT INTO catalog_songs (wikidata_id, title, genres, "
                "title_key, artist_keys) VALUES ('Q1', 'Song', '{rock}', "
                "'song', '{}')"
            )
        )

    def indexes(connection) -> set[str]:
        return {
            index["name"] for index in inspect(connection).get_indexes("catalog_songs")
        }

    def genres(connection) -> list[list[str]]:
        return list(
            connection.execute(text("SELECT genres FROM catalog_songs")).scalars()
        )

    _run(insert_song)
    command.upgrade(config, "0014")

    assert "ix_catalog_songs_genres" in _run(indexes)
    assert _run(genres) == [["rock"]]

    command.downgrade(config, "0013")

    assert "ix_catalog_songs_genres" not in _run(indexes)
    assert _run(genres) == [["rock"]]


@needs_postgres
def test_find_spotify_links_setting_migration_keeps_settings_and_downgrades(
    clean_db,
):
    config = alembic_config(DATABASE_URL)
    command.upgrade(config, "0014")

    def insert_settings(connection):
        connection.execute(
            text(
                "INSERT INTO settings (id, transpose, double_column, font, "
                "font_size, display_mode) VALUES (:id, 3, 1, 'DejaVu', 11, "
                "'inline')"
            ),
            {"id": uuid4()},
        )

    def read_settings(connection):
        return connection.execute(text("SELECT * FROM settings")).one()._asdict()

    _run(insert_settings)
    command.upgrade(config, "0015")

    upgraded = _run(read_settings)
    # Existing instances get the lookup, as new ones do.
    assert upgraded["find_spotify_links"] is True
    assert (upgraded["transpose"], upgraded["font_size"]) == (3, 11)

    command.downgrade(config, "0014")

    downgraded = _run(read_settings)
    assert "find_spotify_links" not in downgraded
    assert (downgraded["transpose"], downgraded["display_mode"]) == (3, "inline")
