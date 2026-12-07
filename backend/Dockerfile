# Pinned to a version and digest so builds are reproducible; Dependabot
# proposes updates.
FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Fail a RUN line when any command in a pipe fails, not only the last one.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# libpango* and libharfbuzz-subset0 are WeasyPrint's runtime libraries (they pull
# in libgobject-2.0-0); without them every PDF export fails (#207).
# postgresql-client provides pg_dump and psql for backups and restores. Its
# major version must match the server's (postgres:16): an older pg_dump
# refuses to dump the server, and a newer one writes settings such as
# transaction_timeout that the server rejects on restore. Debian ships only
# one client version, so it comes from the PostgreSQL apt repository, set up
# by the script in postgresql-common with the signing key that package ships.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core libxml2-dev libxslt1-dev \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    postgresql-client-16 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# The release tag without its "v" (or a commit SHA); /api/health reports it.
ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION}

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
