# Songbook

![CI](https://github.com/xbankov/songbook/actions/workflows/system.yaml/badge.svg)
[![codecov](https://codecov.io/github/xbankov/songbook/graph/badge.svg?token=j2WY740c87)](https://codecov.io/github/xbankov/songbook)
[![Codacy Badge](https://app.codacy.com/project/badge/Grade/50033becb22e4ad3b819448f2a567712)](https://app.codacy.com/gh/xbankov/songbook/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade)

## Overview

The Songbook app is a simple app to host your own songbook database. It can be used to add your own chords in a chorpro format, edit them and print them in a songbook.

## Installation

To get started with the Songbook app, make sure you have Docker and Docker Compose installed on your system.

### Docker Installation

Follow the instructions on the official Docker website to install Docker for your operating system:
[Install Docker](https://docs.docker.com/get-docker/)

### Docker Compose Installation

Docker Compose usually comes bundled with Docker installation. If you need to install Docker Compose separately, follow the instructions here:
[Install Docker Compose](https://docs.docker.com/compose/install/)

## Building and Running the App

Once you have Docker and Docker Compose installed, building and running the Songbook app is straightforward.

### Build

To build the Docker images for the Songbook app, navigate to the project directory in your terminal and run the following command:

```bash
docker compose build
```

This command will download the necessary dependencies and build the Docker images for the app.

### Run

After the build process is complete, you can start the Songbook app by running the following command:

```bash
docker compose up
```

### Accessing the App

Once the app is up and running, you can access it by opening your web browser and navigating to the following URL:

```bash
http://localhost:8080
```

You can access API documentation:

```bash
http://localhost:8000/docs
```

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

## Cloud Deployment

Using MongoDB Atlas (database) and Google Cloud Run (backend)

Create an account and database and copy `database uri`.
<https://www.mongodb.com/products/platform/atlas-database>

Set `MONGODB_URI="<your-database-uri"` before running the application with local backend or put as environmental variable in cloud settings.

Follow this guide to build and deploy backend as docker container to google cloud.
**Hint:** setup maximum instances to 2-3 to save yourself money against DDoS attacks, infinite loop code or sudden spike of interests in your platform.

<https://github.com/sekR4/FastAPI-on-Google-Cloud-Run>

Optional: Use domain name for the app.

## Dev Mode

To access devmode (changes immediatelly applied), it is recommended to run `docker compose up` to spin up `mongodb` and run *dev* version of backend using this .vscode configurations:

```yaml
"cwd": "${workspaceFolder}/backend/src",
"module": "uvicorn",
"args": ["main:app", "--reload", "--port", "8001"],
"jinja": true,
"env": {
    "MONGODB_HOST": "localhost",
},
```

Which could roughly translate to run this in terminal inside `/songbook/backend/src`:

```bash
env MONGODB_HOST=localhost python3 -m uvicorn main:app --reload --port 8001
```

### Standards

Install pre-commit hook

```bash
pip install pre-commit
pre-commit install
```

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
- Source URLs are kept with a song for provenance and refresh; delete the song
  or its source to remove them.
- User-supplied PDFs and tabs are private and are never included in releases.
- This is not legal advice: you are responsible for the material you import and
  for how you use it.

## Acknowledgments

<https://www.chordpro.org/chordpro/support/>
