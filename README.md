# Songbook

![CI](https://github.com/xbankov/songbook/actions/workflows/system.yaml/badge.svg)
[![codecov](https://codecov.io/github/xbankov/songbook/graph/badge.svg?token=j2WY740c87)](https://codecov.io/github/xbankov/songbook)
[![Codacy Badge](https://app.codacy.com/project/badge/Grade/50033becb22e4ad3b819448f2a567712)](https://app.codacy.com/gh/xbankov/songbook/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade)

## Overview

Songbook is a private, self-hosted chordbook for a musician or a small band:
import songs, clean them up in ChordPro, organize them into songbooks, then
print a PDF or play from a tablet or phone. Stack: FastAPI and Postgres, a
Vue 3 frontend, Docker Compose. Direction and status: [docs/ROADMAP.md](docs/ROADMAP.md).

## Features

- ChordPro editor with highlighting, live preview, transposition, key
  detection and clickable chord diagrams; version history with restore.
- Library with tags, an alphabet index, filters and pagination.
- Songbooks with ordering, per-song settings, a table of contents and
  metadata.
- Print-quality PDFs for a song, a selection or a whole songbook (1 or 2
  columns); export to ChordPro, text, ABC or LilyPond.
- Import from Ultimate Guitar search, pisnicky-akordy.cz, URLs, pasted text,
  or a batch of files/zip with a dry run.
- Performance mode: full screen, line highlight, page-turner pedals,
  autoscroll, wake lock; YouTube link per song.
- Practice tools: metronome, tuner, circle of fifths, score and tab player (Guitar Pro and MusicXML).
- Single login, Alembic migrations on startup, optional HTTPS on your own
  domain. A backup and restore API exists, but it does not work in the Docker
  image yet (#208); back up with `pg_dump` as shown below.

## Quick start

You need Docker with Docker Compose.

```bash
cp .env.example .env
```

Edit `.env` before the first start. `.env.example` sets
`ENVIRONMENT=production`, and in production the backend refuses to start with
the default `SECRET_KEY` or `AUTH_PASSWORD`:

- `SECRET_KEY`: generate one with `openssl rand -hex 32`.
- `AUTH_USERNAME` / `AUTH_PASSWORD`: your login.
- `POSTGRES_PASSWORD`: a new password. Compose builds the database URLs
  from it; `DATABASE_URL` in `.env` is used only when the backend runs
  outside Compose.

Then start the stack:

```bash
docker compose up -d --build
```

### Accessing the App

Once the app is up and running, you can access it by opening your web browser and navigating to the following URL:

```text
http://localhost:8081
```

Log in with `AUTH_USERNAME` and `AUTH_PASSWORD` from `.env`. The API
documentation is at <http://localhost:8000/api/docs>.

### Database migrations

The schema is managed with Alembic (`backend/migrations/`). The backend
migrates the database on startup, so upgrading is: back up, update the code,
and rebuild.

```bash
docker compose exec postgres pg_dump -U songbook songbook > songbook-backup.sql
git pull && docker compose up -d --build
```

- **Empty database:** the backend runs `alembic upgrade head`.
- **Database created before Alembic** (by the old `init_db()`): the backend
  checks that it matches the baseline schema, stamps it at revision `0001`, and
  upgrades. No rows are touched. If the schema does not match, the backend
  refuses to start and changes nothing.
- **Manual run:** `docker compose exec backend python -m app.migrate`. Use this
  rather than a plain `alembic upgrade head` for the first run on a pre-Alembic
  database: plain Alembic does not adopt it and fails with "relation already
  exists" (nothing is changed).
- **Restoring a backup** (`/api/backup/restore`) runs in one transaction,
  then migrates the restored schema to the current revision, including
  backups taken before Alembic. If the restore fails (for example, an old
  dump cannot drop a table a newer version references), nothing is changed.
  It also writes a new sync epoch, so offline clients sync again from the
  start. After a restore by hand with `psql`, run
  `docker compose exec backend python -m app.sync_epoch` yourself.
- **Never run `alembic downgrade base` on a real database:** it drops every
  table, including the whole library.

To add a migration after changing a model, run from `backend/` against a dev
database: `alembic revision --autogenerate -m "<change>"`, review the file,
and commit it. CI fails if the models and migrations disagree.

### Your own domain with HTTPS

To serve Songbook on a domain such as `songs.example.com` with an automatic
Let's Encrypt certificate, see [docs/deployment.md](docs/deployment.md):

```bash
DOMAIN=songs.example.com ACME_EMAIL=you@example.com \
  docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build
```

## Development

Run the database, Redis and the backend in Docker, and the frontend with hot
reload. The Vite dev server proxies `/api` to the backend on port 8000:

```bash
docker compose up -d postgres redis backend
npm ci --prefix frontend
npm run dev --prefix frontend      # http://localhost:5173
```

Backend tooling and tests run in a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
scripts/validate.sh                # what CI runs; see AGENTS.md
```

### Android app

The Android app wraps the same web app with
[Capacitor](https://capacitorjs.com/); its native project is
`frontend/android/`. To build a debug APK locally you need Node 24, JDK 21 and
the Android SDK (Android Studio installs it; set `ANDROID_HOME` if Gradle
cannot find it):

```bash
cd frontend
npm ci
npm run build                      # web app into dist/
npx cap sync android               # copy dist/ into the Android project
cd android && ./gradlew assembleDebug
```

The APK is `frontend/android/app/build/outputs/apk/debug/app-debug.apk`. CI
builds the same debug APK on every PR that changes `frontend/` and keeps it
as the `songbook-debug-apk` artifact for 7 days. A debug APK is signed with
Android's shared debug key, so use it for testing only.

#### Installing and updating the Android app

1. On the phone, open the latest
   [release](https://github.com/xbankov/songbook/releases/latest) and download
   `songbook-<version>.apk`.
2. Open the file. Android asks to allow "Install unknown apps" for the
   browser or file manager you opened it from; allow it, then install.
3. Start Songbook and enter the address of your server.

The app updates itself from GitHub Releases. At each start (at most every 6
hours) it checks for a newer release and shows a banner. Settings → App
Updates → "Check for updates" asks again at once. Tapping "Update" downloads
the APK, checks it against its `.sha256` file and opens Android's install
dialog; nothing downloads before that tap. The first time, Android asks to
allow "Install unknown apps" for Songbook; the banner links to that screen.
An update keeps the app's data, such as the server address.

If you would rather use a dedicated updater app,
[Obtainium](https://github.com/ImranR98/Obtainium) can track
`https://github.com/xbankov/songbook` and install the same APKs.

#### Android app releases

Every release tag (`v2.1.0`) also builds a release APK signed with the
project's upload key and attaches `songbook-v2.1.0.apk` and its
`songbook-v2.1.0.apk.sha256` checksum to the GitHub Release. Check a download
with `sha256sum -c songbook-v2.1.0.apk.sha256`. The app's version name is the
tag without the `v`; its version code is the release workflow's run number.

**The signing key is permanent.** Android installs an update only if it is
signed with the same key and has a higher version code. If the key is lost,
every user has to uninstall the app, losing its data, and install a new one.
Keep a backup of the keystore and its passwords outside GitHub, for example
in a password manager.

One-time setup, on a machine with a JDK:

```bash
keytool -genkeypair -v -keystore songbook-release.jks -alias songbook \
  -keyalg RSA -keysize 4096 -validity 10000
base64 -w0 songbook-release.jks     # value of KEYSTORE_BASE64
```

Add four repository secrets (Settings → Secrets and variables → Actions):
`KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`, `KEY_ALIAS` (`songbook` above) and
`KEY_PASSWORD`. The release fails with the names of any missing secrets.
Running the "Android release APK" workflow by hand builds a signed APK from
any branch as a workflow artifact, for testing only: its version code is
counted separately from releases, so do not install it on a device that
should take release updates.

To build a signed release APK locally, set `ANDROID_KEYSTORE_FILE`,
`ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`
and run `./gradlew assembleRelease`.

Optional: `pip install pre-commit && pre-commit install` runs the formatters
on commit.

Contributing rules, the review gate and the PR format are in
[AGENTS.md](AGENTS.md).

## Song sources and copyright

Songbook is a private, self-hosted library. It does not bundle lyrics, chord
charts, or Guitar Pro tabs, and it does not run a public catalog.

- Import is always user-initiated: paste, a file or zip, a URL you provide, or a
  search result you choose.
- Ultimate Guitar imports are fetched only on request, rate-limited, and never
  crawled in the background. Respect the site's robots policy and terms.
- Sites that block automated access (for example Supermusic and
  pisnicky-akordy.cz) use the paste fallback.
- Imported content stays in your instance. Do not use Songbook to redistribute
  copyrighted songs.
- Source URLs are kept with a song for provenance and refresh.
- Deleting a song hides it everywhere, but its text, files and source URLs stay
  in the database and in backups, so offline clients can sync the delete.
- User-supplied PDFs and tabs are private and are never included in releases.
- This is not legal advice: you are responsible for the material you import and
  for how you use it.

## Acknowledgments

<https://www.chordpro.org/chordpro/support/>
