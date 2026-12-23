# The ERP image. It carries only the fictitious data (data/demo, data/maple and the shared data/inventory.json,
# production.json, sales.json): a client's real data (data/suppliers.json, purchase_orders.json, receptions.json,
# gl_accounts.json, cost_centers.json) is never copied into an image (docs/decisions/0015), so the "full" dataset
# falls back to data/demo here.
FROM python:3.12-slim-bookworm

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# pg_dump 16 (same major version as the PostgreSQL server) for Administration > Backups; the libraries WeasyPrint
# needs to make the PDF of the sales documents (Pango, HarfBuzz) and one font family with the French accents
# (DejaVu), powererp/core/pdf.py, decision 0041 §4.6. No recommended packages: the image stays small.
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
 && apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py alembic.ini gunicorn.conf.py ./
COPY powererp/ ./powererp/
COPY migrations/ ./migrations/
COPY static/ ./static/
COPY help/ ./help/
# the fictitious data only: the demo company (SkyAI), the maple products company (the default scenario), and the
# products, taxes, shop floor and sales shared by the scenarios
COPY data/demo/ ./data/demo/
COPY data/maple/ ./data/maple/
COPY data/inventory.json data/production.json data/sales.json ./data/

# The ERP runs as a user without rights on its own files; it writes only to /app/backups and /app/instance.
# Database: PostgreSQL, set DATABASE_URL (postgresql://user:password@host:5432/powererp).
# The schema is created and migrated by the ERP when it starts (Alembic).
# Backups (Administration > Backups) go to /app/backups by default: mount it to keep them outside the container
# (a folder of the host must be writable by uid 10001: chown 10001:10001 <folder>).
# /app/instance: initial-admin-password.txt, the password generated for the first administrator when
# ERP_ADMIN_PASSWORD is not set (never in the log, docs/decisions/0014). Keep it on a volume until it is read.
RUN useradd --system --uid 10001 --user-group --home-dir /app --shell /usr/sbin/nologin powererp \
 && mkdir -p /app/backups /app/instance \
 && chown powererp:powererp /app/backups /app/instance && chmod 700 /app/instance
VOLUME ["/app/backups", "/app/instance"]
ENV BACKUP_DIR=/app/backups \
    PORT=5050 \
    TZ=America/Toronto \
    ERP_TIMEZONE=America/Toronto
EXPOSE 5050
USER powererp

# gunicorn (gunicorn.conf.py): the master runs the migrations once, then WEB_CONCURRENCY workers start,
# GUNICORN_THREADS threads each, GUNICORN_TIMEOUT
CMD ["gunicorn", "app:app"]
