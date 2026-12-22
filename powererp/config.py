"""Settings read from the environment."""

from __future__ import annotations

import os

# Local development database (docker-compose.yml in this folder publishes PostgreSQL on port 5433).
# 127.0.0.1 rather than localhost: on Windows, "localhost" goes through IPv6 and Docker's port proxy, which
# adds ~40 ms to every statement larger than one network packet.
DEFAULT_DATABASE_URL = "postgresql+psycopg://powererp:powererp@127.0.0.1:5433/powererp"


def database_url(url: str | None = None) -> str:
    """DATABASE_URL, normalized for SQLAlchemy + psycopg 3 (postgres:// and postgresql:// are accepted)."""
    url = (url or os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL).strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def owner_database_url() -> str | None:
    """ERP_OWNER_DATABASE_URL (normalized as DATABASE_URL), None when not set: the owner of the tables, for the
    migrations, the start-up loads, the backups, the purge and the privacy work (docs/decisions/0038 §2). Set it when
    DATABASE_URL connects as the application role (powererp_app, under row-level security); without it the
    application's own connection does that work (a single-client deployment that connects as the owner)."""
    raw = (os.environ.get("ERP_OWNER_DATABASE_URL") or "").strip()
    return database_url(raw) if raw else None


def masked(url: str) -> str:
    """The URL without its password, for logs."""
    head, sep, tail = url.rpartition("@")
    if not sep:
        return url
    scheme, _, cred = head.partition("://")
    user = cred.split(":", 1)[0]
    return f"{scheme}://{user}:***@{tail}"


# ---------------------------------------------------------------- tenancy (docs/decisions/0038 §6)
TENANCY_SINGLE = "single"
TENANCY_SAAS = "saas"
TENANCIES = (TENANCY_SINGLE, TENANCY_SAAS)


def tenancy() -> str:
    """ERP_TENANCY: "single" (default: one client per deployment, as before) or "saas" (the online server, many
    accounts in one database). Any other value is a configuration mistake: ValueError, never a silent "single"."""
    value = (os.environ.get("ERP_TENANCY") or TENANCY_SINGLE).strip().lower()
    if value not in TENANCIES:
        raise ValueError(f"ERP_TENANCY must be one of {', '.join(TENANCIES)} (got {value!r})")
    return value


def is_saas() -> bool:
    return tenancy() == TENANCY_SAAS


# ---------------------------------------------------------------- environment
def is_development() -> bool:
    """ERP_ENV=development: a developer's or a demo machine, never production (the default: unset or any other
    value). It turns on FLASK_DEBUG in `python app.py` and, in SaaS mode, the development mail folder
    (ERP_MAIL_FILE_DIR, powererp/core/mail.py)."""
    return os.environ.get("ERP_ENV", "").strip().lower() == "development"
