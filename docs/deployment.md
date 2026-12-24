# Deploying Songbook on your own domain (HTTPS)

This guide puts a self-hosted Songbook on a domain such as
`songs.example.com` with a free, auto-renewing certificate (#22). Caddy uses
Let's Encrypt, with ZeroSSL as its built-in fallback.
It uses [Caddy](https://caddyserver.com/) as the HTTPS reverse proxy through
`docker-compose.tls.yml`.

```
browser ──HTTPS──▶ caddy :443 ──▶ frontend :80 (app + /api proxy) ──▶ backend :8000
```

## 1. Before you start

- A server with Docker and Docker Compose, and ports **80** and **443** open to
  the internet. Let's Encrypt connects to port 80 to issue the certificate.
- A domain you control.
- A working `.env` (copy `.env.example`). Set a strong `SECRET_KEY` and
  `AUTH_PASSWORD`; production mode refuses the defaults.

## 2. Point the domain at the server

At your DNS provider, create an `A` record (and an `AAAA` record if the server
has IPv6) for the name you want:

| Type | Name    | Value                                |
| ---- | ------- | ------------------------------------ |
| A    | `songs` | your server's public IPv4            |
| AAAA | `songs` | your server's public IPv6 (optional) |

Check it before continuing. This should print your server's address:

```bash
dig +short songs.example.com
```

## 3. Start with HTTPS

Add these to `.env`, or export them in the shell:

```bash
DOMAIN=songs.example.com
ACME_EMAIL=you@example.com   # Let's Encrypt expiry notices
```

Then start the stack with the TLS override:

```bash
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.tls.yml logs -f caddy
```

When Caddy logs `certificate obtained successfully`, open
`https://songs.example.com`. Plain HTTP redirects to HTTPS, and the certificate
renews automatically. Caddy keeps it in the `caddy-data` volume, so do not
delete that volume or you may hit Let's Encrypt rate limits.

With the override, the backend (`8000`) and frontend (`8081`) ports are **not**
published on the host. Everything goes through HTTPS on 443. The app calls the
API on its own origin, so no CORS or `VITE_API_URL` change is needed.

The Android app is the exception: it runs from `https://localhost` on the
phone and calls the server across origins. To use it, add that origin to
`CORS_ORIGINS` in `.env` and restart the backend:

```bash
CORS_ORIGINS=https://songs.example.com,https://localhost
```

On first start the app asks for the server address (`https://songs.example.com`)
and checks it with `/api/health`. It accepts only `https://` addresses.

Use the same two `-f` files for every later `docker compose` command
(`pull`, `up`, `logs`, `exec`). Without them, Compose starts the stack without
Caddy and with the plain-HTTP ports published.

## 4. Upgrades and backups

Follow "Database migrations" in the README: back up, then
`git pull && docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build`.

### Published images instead of building

Every release publishes the backend and frontend images to GHCR (GitHub's
container registry) for `linux/amd64` and `linux/arm64` (Raspberry Pi, Apple
Silicon):

| Image                               | Tags                       |
| ----------------------------------- | -------------------------- |
| `ghcr.io/xbankov/songbook-backend`  | `v2.1.0`, `v2.1`, `latest` |
| `ghcr.io/xbankov/songbook-frontend` | `v2.1.0`, `v2.1`, `latest` |

`latest` and `vX.Y` follow the newest release; a pre-release such as
`v2.1.0-rc.1` gets only its own tag. To run a release without building, set
`SONGBOOK_VERSION` to its tag (default `latest`) and use `--no-build`:

```bash
export SONGBOOK_VERSION=v2.1.0
docker compose -f docker-compose.yml -f docker-compose.tls.yml pull
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --no-build
```

You still need the checkout (or at least the Compose files, `deploy/` and
`.env`). The images already carry their version, so `APP_VERSION` is not
needed. Upgrade by backing up, changing `SONGBOOK_VERSION` and running the
same two commands. A plain `up -d` without `--build` or `--no-build` also
pulls the published image when none exists locally, so pass one of the two
flags to say which you mean.

The home server's instance upgrades itself on release tags; see §5.

## 5. Releases and auto-deploy (home server)

The home server runs Songbook as its own Compose project from the private
[`home-server`](https://github.com/xbankov/home-server) repository: the app is
the `services/songbook/app` git submodule and the stack is
`services/songbook/compose.yaml`. A self-hosted GitHub Actions runner in that
repository checks for a new release every ten minutes and deploys it.

A **release** is an annotated `v*` tag on `main`:

```bash
git tag -a v2.0.1 -m "Songbook 2.0.1"
git push origin v2.0.1
```

Tag only a commit whose CI is green. Until the first tag exists, the runner
deploys the tip of `main`.

Pushing the tag starts the `Release` workflow (`.github/workflows/release.yml`):

- it refuses a tag that is not `vX.Y.Z` (optionally `-suffix`) or not on `main`;
- it builds the signed Android APK and its SHA-256 checksum (needs the
  signing secrets; see the README, "Android app releases");
- only if the APK build passes, it builds and pushes both images to GHCR for
  amd64 and arm64 (see §4), so a failed APK build publishes nothing;
- it then creates a GitHub Release with notes generated from the merged PRs,
  grouped by PR label (`enhancement`, `bug`, `dependencies`, then the rest;
  see `.github/release.yml`), and attaches the APK and checksum. Label PRs
  so they land in the right group.

After the first release, a maintainer makes both GHCR packages public once
(package page → Package settings → Change visibility); GHCR creates new
packages as private. Docker Hub keeps receiving the backend image from the CI
run on every `main` commit, as before.

### App version

The version shown in `/api/health`, the API docs and Settings comes from the
`APP_VERSION` build argument, baked into the images when they are built:

- set it to the release tag without its `v`: tag `v2.1.0` → `APP_VERSION=2.1.0`;
- Compose reads it from the shell or `.env` and passes it to the backend,
  worker and frontend builds;
- unset, the app reports `dev`; CI builds its images with the commit SHA.

Build a checked-out tag with its version:

```bash
APP_VERSION="$(git describe --tags --always | sed 's/^v//')" \
  docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build
```

On a commit past the newest tag, `git describe` gives a value such as
`2.1.0-3-gabc1234` (three commits after `v2.1.0`). The home-server deploy
script must set `APP_VERSION` the same way when it rebuilds the stack.

A deploy:

- resets the deployment checkout to `main` and updates the submodule;
- checks out the newest `v*` tag;
- stops the app containers so no write can land after the dump;
- takes a `pg_dump` into `SONGBOOK_DATA_DIR/backups` (the last 10 are kept)
  and keeps the new dump until the health check passes;
- rebuilds and recreates the stack, then waits for `/api/health`;
- on a failed health check after migrations ran, stops the stack, restores
  that pre-deploy dump and starts the previous tag. The dump is never deleted
  before a successful health check.

The only downtime is the dump plus rebuild and health check; the app is not
serving while the backup is taken, so a save cannot be lost by a rollback.

Manual deploy or rollback on the server:

```bash
cd /home/ubuntu/songbook-deploy
git fetch origin main && git reset --hard origin/main
git submodule update --init --recursive
./scripts/songbook-deploy.sh                 # the newest tag
./scripts/songbook-deploy.sh v2.0.0          # a specific tag
SONGBOOK_FORCE=1 ./scripts/songbook-deploy.sh  # rebuild the current tag
```

A release that ran a database migration **cannot** be rolled back by switching
the tag alone. Stop the stack, restore the dump taken immediately before that
deploy, then start the previous tag. The deploy script already stops the app
before taking the dump, so there are no writes to lose. Do not delete that dump
until the release has been healthy (and a fresh backup exists). The home-server
README documents the restore command for its Compose project.

After every restore that does not go through `/api/backup/restore`, write a
new sync epoch once the backend is running:

```bash
docker compose exec backend python -m app.sync_epoch
```

A restore moves the library back in time, behind the position each offline
client has synced to. The new epoch makes those clients sync again from the
start instead of missing changes. The restore endpoint does this itself; the
home-server deploy script must run the command after its rollback restore.

Data lives outside the checkout (`SONGBOOK_DATA_DIR`, set to
`/home/ubuntu/songbook-data` on the home server), so resets and rebuilds never
touch it. The instance is on the LAN at `http://192.168.178.50:8081`; the
runner, secrets and stack are documented in the home-server README.

## 6. Song catalog (optional)

The song catalog is a local list of songs with their Spotify track and
YouTube video IDs, so the app can find a song's listening links without a
live API call (`GET /api/catalog/match?title=…&artist=…`). Importing it is
optional: with an empty catalog the app works as before, and the lookup
answers 404.

Import it, or refresh it to the catalog pinned in the running version:

```bash
docker compose -f docker-compose.yml -f docker-compose.tls.yml \
  exec backend python -m app.catalog import
```

- The command downloads the pinned catalog file, checks its size and SHA-256,
  and replaces the whole catalog in one transaction.
- Running it again refreshes the catalog without duplicates.
- A failed download, a wrong checksum, or a file that is too large or
  malformed stops the import with a message; the previous catalog stays.
- An interrupted download resumes on the next run.
- It never runs at startup. To skip the catalog, do not run the command.

Disk use:

- Hard limits: the download is at most 1 GB, and so is the CSV inside it.
- The pinned export (`2026-12-24`) has 53,135 songs in a 2.4 MB download.
  Imported, the table takes about 27 MB; an import takes about 15 seconds.
- The download is kept in the uploads volume as
  `/uploads/catalog/catalog-<version>.csv.gz`, so a re-run does not fetch it
  again. Delete older versions there to free space; the import downloads
  any missing file again.
- In Postgres the `catalog_songs` table takes about the size of the unpacked
  CSV, plus its title index.

Attribution: the catalog comes from [Wikidata](https://www.wikidata.org/),
whose data is free to use under
[CC0](https://creativecommons.org/publicdomain/zero/1.0/). Credit is not
required; we thank the Wikidata contributors.

Maintainers publish a new catalog file like this:

1. Build it with `python -m app.catalog export catalog-<version>.csv.gz`.
2. Attach it to a new GitHub release tagged `catalog-<version>`, and mark the
   release as a **pre-release**. The Android app's update check reads
   GitHub's latest release, so a catalog release must never become the
   latest one.
3. Pin its version, URL, size in bytes and SHA-256 in `PINNED_DATASET`
   (`backend/app/services/catalog.py`).

## Troubleshooting

| Symptom                                     | Likely cause                                                                             |
| ------------------------------------------- | ---------------------------------------------------------------------------------------- |
| Caddy logs `challenge failed` / `timeout`   | Port 80 is blocked by a firewall, or DNS does not point at this server yet               |
| `too many certificates already issued`      | The `caddy-data` volume was deleted repeatedly; wait, or test with a different subdomain |
| Browser shows a certificate for `localhost` | `DOMAIN` was empty or `localhost`; Caddy then issues a local, untrusted certificate      |
| `DOMAIN is required` when running Compose   | Set `DOMAIN` and `ACME_EMAIL` in `.env` or the shell                                     |

## Other reverse proxies

If you already run Traefik, nginx, or a Cloudflare Tunnel, skip the override
and point your proxy at the frontend container (port `8081` on the host, or
`frontend:80` on the `songbook-net` network), and terminate TLS there. The app
uses relative URLs and same-origin API calls, so it needs no forwarded-header
configuration. Note that the frontend's nginx sets `X-Forwarded-Proto` to its
own scheme (`http`), so the backend does not see the original scheme; nothing
in the app depends on it today.

### Client IP and the sign-in limit

After five failed sign-ins within a minute, the backend refuses further
attempts from that client IP until the minute has passed. It takes the client
IP from `X-Forwarded-For` only when the request comes from an address in
`FORWARDED_ALLOW_IPS` (default `172.16.0.0/12`, Docker's usual network range),
so outside clients cannot fake it.

- Check the range of your Compose network with
  `docker network inspect songbook_songbook-net --format '{{(index .IPAM.Config 0).Subnet}}'`.
- If it is outside `172.16.0.0/12`, set `FORWARDED_ALLOW_IPS` in `.env` to that
  subnet and restart the backend.
- If the range is wrong, every client shows up as the proxy's address and
  shares one limit: five failures by anyone block sign-in for everyone for a
  minute.
- Your own proxy must replace, not pass on, a client's `X-Forwarded-For`
  (Caddy and Traefik do this by default).
