# Sync protocol v1

How an offline client (the mobile app, #70) keeps a full copy of the library
and sends its offline changes back. The server is the source of truth. This
document is the contract; the code follows it.

## Decisions

| Topic           | v1 decision                                                                          |
| --------------- | ------------------------------------------------------------------------------------ |
| Change tracking | A `sync_changes` table with a server sequence id; clients pull from a cursor on it   |
| Deletes         | Soft delete: a `deleted_at` column on songs and songbooks                            |
| Offline work    | Clients may create, edit and delete while offline                                    |
| Stale pushes    | Last write wins; the response carries the overwritten server copy so the app warns   |
| Library scope   | One library per server (single-user, see the roadmap); no `library` parameter        |
| Auth            | The existing login (Bearer access token); per-device API keys replace it with #75    |
| Binary content  | Not synced in v1 (tabs, audio, sources, cover images); content hashes come later     |
| Web app         | Keeps using the REST API; REST changes are recorded and reach clients like any other |

## Records

Two record types are synced. Each one is sent whole: there are no field-level
patches, so a client never has to merge partial updates.

### `song`

| Field                      | Type              | Notes                                                   |
| -------------------------- | ----------------- | ------------------------------------------------------- |
| `id`                       | UUID              | Client-generated for offline creates                    |
| `title`, `artist`          | string, 1–512     | Required, not blank                                     |
| `capo`                     | int               | Default 0                                               |
| `key`                      | string or null    | At most 16 characters                                   |
| `body`                     | string            | ChordPro text                                           |
| `metadata`                 | object            | Free-form, as in the REST API                           |
| `tags`                     | list of strings   | Tag names; unknown names are created on push            |
| `version`                  | int               | Server-owned; the server adds 1 on every applied change |
| `created_at`, `updated_at` | ISO 8601 datetime | Server-owned                                            |

Every applied song change also adds a row to the song's version history, as
the REST API does. A song overwritten by a stale push can be restored from
that history.

### `songbook`

| Field                            | Type              | Notes                                   |
| -------------------------------- | ----------------- | --------------------------------------- |
| `id`                             | UUID              | Client-generated for offline creates    |
| `name`                           | string, 1–512     | Required, not blank                     |
| `description`, `author`, `genre` | string or null    | Same limits as the REST API             |
| `date`                           | date or null      |                                         |
| `subtitle`, `difficulty`         | string or null    | Same limits as the REST API             |
| `chord_diagrams`                 | string            | `none`, `uncommon` or `all`             |
| `print_settings`                 | object or null    | Same shape as the REST API              |
| `entries`                        | list              | The whole ordered entry list, see below |
| `created_at`, `updated_at`       | ISO 8601 datetime | Server-owned                            |

An entry is `{id, song_id, transpose, double_column, capo}`. Its position in
the list is its order. Adding, removing, reordering or editing an entry is a
change to the songbook, so the entry list never needs its own merge rules.
On push, `transpose` is -11 to 11, `double_column` is 0 or 1 and `capo` is
null (the song's own capo) or 0 to 11, as in the REST API. Entry ids are
client-generated for new entries and unique across all songbooks.

An entry whose song is deleted stays stored but is left out of pulls and of
the REST API. It comes back if the song is restored.

A client never sees these hidden entries, so the entry list it pushes leaves
them out. The server keeps them instead of deleting them:

- A stored hidden entry that is not in the pushed list is kept.
- It goes right after the nearest entry before it in the stored order that
  is also in the pushed list, or at the start when there is none.
- Hidden entries that land in the same place keep their stored order.

Reordering a songbook through the REST API follows the same rules.

## Change tracking

Table `sync_changes`, one row per record:

| Column        | Notes                                                 |
| ------------- | ----------------------------------------------------- |
| `entity_type` | `song` or `songbook`                                  |
| `entity_id`   | The record id; (`entity_type`, `entity_id`) is unique |
| `seq`         | Bigint from a Postgres sequence, unique, indexed      |
| `deleted`     | True when the record is soft-deleted                  |
| `changed_at`  | Server time of the change                             |

- Every change to a record, from sync or from the REST API, sets its row's
  `seq` to the next sequence value. The sequence starts at 1. Only the latest change per record is kept,
  so the feed stays as large as the library, not as large as its history.
- Changes are recorded in one place (a SQLAlchemy flush hook), so imports,
  song packs and future endpoints cannot forget it. Changes to tags,
  song versions or songbook entries count as changes to their song or
  songbook.
- Writers take a transaction-level advisory lock before they take a `seq`.
  Without it, a transaction that got a lower `seq` could commit after a
  reader had already moved past it, and that change would never reach the
  client. With one user, the lock costs nothing noticeable.
- Deleting or restoring a song also counts as a change to the songbooks that
  hold it, because their visible entries change.
- The migration that adds the table gives every existing song and songbook a
  row, so the first pull after the upgrade returns the whole library.
- Soft-deleted rows are kept, so any cursor stays valid. Purging them is
  out of v1.

### Soft delete

- `songs.deleted_at` and `songbooks.deleted_at`, nullable. A delete sets it,
  and a restore clears it.
- The REST API delete endpoints set `deleted_at` instead of deleting rows.
  REST lists, searches, exports and songbook PDFs leave out deleted records;
  fetching a deleted record by id answers 404 as before.

## Cursor

- The cursor is an opaque string. Clients store it and send it back unchanged.
- It encodes the library epoch and the last `seq` the client has seen.
- The epoch is a UUID in a one-row `sync_state` table. It must change after
  every restore, because a restore moves the library and the `seq` sequence
  back in time, behind every client's cursor. Without a new epoch, those
  clients would silently miss the changes that reuse the old `seq` values.
- The restored dump brings back its own old epoch, so every restore path
  writes a new one after the dump is loaded, through one shared function
  that also has a command-line entry point:
  - `POST /api/backup/restore`, right after it brings the schema up to date;
  - the deploy script's rollback, after it restores the pre-deploy dump;
  - a manual restore: the code that adds the epoch also adds the command to
    the restore steps in `docs/deployment.md`.
- A cursor from another epoch, or one the server cannot read, answers
  `410 Gone` with `{"detail": "...", "code": "cursor_reset"}`, on a pull or
  a push. A push that answers `410` applies nothing.
- After a `410`, the client drops its cursor and sets `base_seq` to 0 on
  every `update` and `delete` in its outbox. Those `base_seq` values count
  from the old epoch, so comparing them with the restored `seq` values could
  hide a conflict; 0 is below every `seq`, so the server reports each of them
  as stale with `overwritten`. The client then pulls from the start and
  pushes its outbox again. Replayed mutations are safe (see "Idempotency").

## Pull

`GET /api/sync/changes?since=<cursor>&limit=<n>`

- `since` is optional. Without it, or when it is empty, the client gets the
  whole library: this is the first sync.
- `limit` is 1–1000, default 500.
- Changes are returned in `seq` order.

```json
{
  "cursor": "opaque",
  "has_more": false,
  "changes": [
    { "type": "song", "id": "…", "op": "upsert", "seq": 41, "data": { "…": "…" } },
    { "type": "songbook", "id": "…", "op": "delete", "seq": 42, "deleted_at": "…" }
  ]
}
```

- `upsert` carries the whole record; the client replaces its copy.
- `delete` carries the id and `deleted_at`; the client removes its copy, or
  ignores it if it has none.
- `cursor` points after the last change in the page. While `has_more` is
  true, the client pulls again with it at once.
- A page with no changes returns the cursor it was given, so the client
  keeps its place.
- A pull takes the shared form of the writers' advisory lock. It waits for
  a writer that holds a `seq` but has not committed, so it never moves past
  that `seq`. Pulls do not wait for each other.
- A record the feed lists but the database no longer holds is sent as a
  `delete`, with the feed row's `changed_at` as `deleted_at`.

## Push

`POST /api/sync/push`

```json
{
  "cursor": "opaque or null",
  "mutations": [
    {
      "mutation_id": "client UUID",
      "type": "song",
      "op": "create",
      "id": "client UUID",
      "base_seq": null,
      "data": { "…": "…" }
    }
  ]
}
```

- `cursor` is the client's stored cursor, so the server can check that every
  `base_seq` counts from the current epoch. A cursor from another epoch
  answers `410 cursor_reset` (see "Cursor"). It is null only before the
  client's first pull; then an `update` or `delete` is `rejected` with code
  `invalid`, because its `base_seq` cannot be checked.
- `op` is `create`, `update` or `delete`. `create` and `update` carry the
  whole record in `data`, without server-owned fields; `delete` has no `data`.
- `base_seq` is the last `seq` the client knows for the record: from its
  last pull, or from the `applied` result of its own last push for it. It is
  null for `create` and required for `update` and `delete`; anything else is
  `rejected` with code `invalid`.
- The outbox holds at most one unsent mutation per record, so a client never
  reports its own earlier edit as a conflict. A new change to a record
  replaces its unsent mutation, which keeps its place in the outbox:

  | Unsent   | New change | Outbox after                                |
  | -------- | ---------- | ------------------------------------------- |
  | `create` | edit       | `create` with the new data                  |
  | `create` | delete     | nothing; the server never saw the record    |
  | `update` | edit       | `update` with the new data, same `base_seq` |
  | `update` | delete     | `delete`, same `base_seq`                   |

  When a dropped `create` was a song, the client also removes its entries
  from unsent songbook mutations, which would otherwise be `rejected` with
  `unknown_song`.

  A change made while a push is in flight is queued once that push answers,
  with `base_seq` from the record's `applied` result (or its old `base_seq`
  when the result is `rejected`).

- At most 100 mutations and 2 MiB per request; more answers `413`. A request
  that is not valid JSON or does not match the schema answers `422`, and
  nothing is applied.
- Mutations are applied one by one, in order, each in its own savepoint. A
  client sends its outbox in the order the user made the changes, so a song
  is created before a songbook adds it.

### Response

```json
{
  "results": [
    {
      "mutation_id": "…",
      "status": "applied",
      "seq": 43,
      "replayed": false,
      "overwritten": null,
      "error": null
    }
  ]
}
```

One result per mutation, in the same order:

| `status`   | Meaning                                                                                  |
| ---------- | ---------------------------------------------------------------------------------------- |
| `applied`  | The change is stored. `seq` is the record's current `seq`, or null if no record exists   |
| `rejected` | Not stored, and retrying will not help. `error` is `{code, detail}`; the client shows it |

The response has no cursor: a client changes its cursor only from pulls, so
it cannot skip changes other writers made while it pushed.

The client removes every mutation that has a result from its outbox. After a
push, it pulls from its stored cursor to get the server's copy of the records
it pushed and anything else that changed.

The server may add to a song the push created: when the local catalog is
sure of the song's Spotify track, it adds the link to `metadata` after the
results are made, unless the Spotify lookup setting is off. The `seq` in the
result is then that of the song as the client sent it, and the pull after
the push brings the song with the link.

### Conflicts: last write wins

A mutation is stale when the record's current `seq` is greater than its
`base_seq`: someone else changed the record after the client last pulled it.

- A stale mutation is still applied: the last write wins.
- Its result has `overwritten`: the whole server record (or `null` data and
  `"deleted": true` if it was deleted) as it was just before the push. The
  app shows a warning with it, so nothing is lost silently.
- The outcome is fixed by the server's order of arrival, so two clients that
  push the same changes in the same order always end in the same state.

| Client op | Server record              | Result                                                            |
| --------- | -------------------------- | ----------------------------------------------------------------- |
| `create`  | Does not exist             | `applied`                                                         |
| `create`  | Exists (id taken)          | `rejected`, code `id_conflict`                                    |
| `update`  | Unchanged since `base_seq` | `applied`                                                         |
| `update`  | Changed since `base_seq`   | `applied`, with `overwritten`                                     |
| `update`  | Deleted                    | `applied`: the record is restored, with `overwritten` (`deleted`) |
| `update`  | Never existed              | `rejected`, code `not_found`                                      |
| `delete`  | Unchanged since `base_seq` | `applied`                                                         |
| `delete`  | Changed since `base_seq`   | `applied`, with `overwritten`                                     |
| `delete`  | Already deleted            | `applied`, no change and no new `seq`                             |
| `delete`  | Never existed              | `applied`, no change (the client's goal is already met)           |
| any       | Invalid `data`             | `rejected`, code `invalid`, with the validation message           |
| songbook  | Entry names a missing song | `rejected`, code `unknown_song`                                   |
| songbook  | Entry id is another book's | `rejected`, code `id_conflict`                                    |

A songbook entry may name a deleted song: the entry is stored and stays
hidden until the song is restored. Hidden entries the client left out of a
songbook `update` are kept, as "Records" describes.

### Idempotency

- Table `sync_mutations`: `mutation_id` (primary key), `received_at` and the
  stored result.
- A mutation whose `mutation_id` is already stored is not applied again. Its
  stored result comes back with `replayed: true`. This covers a client that
  lost the response and retries, and the replay after a `cursor_reset`.
- The stored result is written in the same savepoint as the change, so a
  change and its record of being applied commit together or not at all.
- A `rejected` result is stored too, so a replay gets the same answer even
  when the library has changed since and the mutation would now apply.
- A mutation repeated within one push is a replay of its first copy.
- Pushes take a transaction-level advisory lock of their own, so a retry
  sent while the first push still runs waits for it and then replays.
- Rows are kept in v1; each is small.

## Errors

| Status | When                                                               |
| ------ | ------------------------------------------------------------------ |
| `401`  | Missing or expired access token; the client logs in again          |
| `410`  | `cursor_reset`, see "Cursor"                                       |
| `413`  | Push larger than 100 mutations or 2 MiB                            |
| `422`  | Malformed request: bad `limit`, unknown `type` or `op`, bad JSON   |
| `5xx`  | Server error; nothing in the request was committed, so retry later |

Errors use the API's usual `{"detail": "..."}` body. Sync-specific errors add
a machine-readable `code`.

## Client duties

- Store the cursor and the outbox in local storage (SQLite), and update both
  in one local transaction with the data they belong to.
- Give every mutation a new UUID `mutation_id` when it is queued, and keep it
  across retries.
- Generate record ids (UUID v4) for offline creates.
- Push, then pull; after a `cursor_reset`, pull first. Keep pushing and pulling until `has_more` is false and the
  outbox is empty.
- Show a warning for every result with `overwritten`, and an error for every
  `rejected` result.

## Tests the server must have

- First sync: an empty cursor returns the whole library and a cursor.
- Incremental sync: only records changed after the cursor are returned.
- Two clients: both end with the same records, none duplicated or lost.
- Delete propagation: a delete on one client reaches the other as `delete`.
- Conflict: a stale update is applied and returns `overwritten`, the same way
  every time.
- No false conflict: a push, then an update with `base_seq` from its result,
  is applied without `overwritten`.
- `base_seq` rules: null on `update` or `delete`, or set on `create`, is
  `rejected` with `invalid`.
- Idempotency: replaying a mutation returns the stored result and changes
  nothing.
- Cursor reset: a cursor from an old epoch answers `410`.
- Restore: after `POST /api/backup/restore`, the epoch is new and a cursor
  from before the restore answers `410`.
- Push across a restore: a push with a cursor from before the restore
  answers `410` and applies nothing; after the reset, an `update` with
  `base_seq` 0 is applied with `overwritten`.
- Push without a cursor: a `create` is applied, an `update` or `delete` is
  `rejected` with `invalid`.
- Hidden entries: a songbook `update` that leaves out an entry for a deleted
  song keeps it in its place; restoring the song brings the entry back in
  pulls.
- REST changes from the web app show up in the feed.
