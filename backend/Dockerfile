FROM python:3.12-slim

# libpango* and libharfbuzz-subset0 are WeasyPrint's runtime libraries (they pull
# in libgobject-2.0-0); without them every PDF export fails (#207).
# postgresql-client provides pg_dump and psql for backups and restores. Its
# major version must be at least the server's (postgres:16), because pg_dump
# refuses to dump a newer server; pinning the major makes the build fail
# instead of silently installing an older client.
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core libxml2-dev libxslt1-dev \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    postgresql-client-17 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
