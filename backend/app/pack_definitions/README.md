# Song pack definitions

Each `<id>.json` file here describes one open song collection that a
Songbook instance can download and import on request. The repository holds
only these definitions, never the songs.

Before adding a definition, read the source's licence and terms and write a
short summary in `licence`. Leave out sources whose terms forbid downloading
or keeping the songs in a private library.

```json
{
  "id": "example-pack",
  "name": "Example pack",
  "url": "https://example.org/songs.zip",
  "format": "zip",
  "parser": "batch",
  "licence": "CC BY 4.0; keep the source URL with each song.",
  "size_bytes": 1048576,
  "sha256": null
}
```

- `id`: lowercase letters, digits and dashes; the same as the file name.
- `name`: shown to the user and used as the tag of every imported song.
- `url`: the archive to download (`http` or `https`).
- `format`: `zip`, a zip of song files.
- `parser`: `batch`, the ChordPro and chords-over-lyrics parser of the file
  upload.
- `licence`: summary of the licence or terms.
- `size_bytes`: the archive's size; a larger download is refused.
- `sha256`: optional checksum of the archive; a mismatch is refused.

List, preview and import packs from the backend container:

```sh
python -m app.song_packs list
python -m app.song_packs dry-run <id>
python -m app.song_packs import <id> [--select 0,2,5] [--include-duplicates]
```
