"""What gunicorn.conf.py runs (here so it can be tested without gunicorn, which does not run on Windows).

- migrate(): in the gunicorn master, before any worker starts (on_starting): the Alembic migrations, once, under the
  start-up advisory lock (database.startup_lock: two containers starting together still take turns). The master has
  no worker timeout, so a long upgrade is never killed half-way. The workers' create_app() then finds the schema at
  head (its own upgrade is a no-op) and only does the short steps: secret key, first administrator, seed.
- claim_scheduler(): in each new worker (post_fork): only the worker holding a file lock runs the automatic backups.
"""

from __future__ import annotations

import importlib
import os
from typing import IO, Any

from powererp import config, database


def migrate(log: Any = None) -> None:
    """alembic upgrade heads on DATABASE_URL, then close the master's connections (the workers open their own;
    a connection must never be shared across a fork)."""
    url = database.init(None, migrate=True)
    if log is not None:
        log.info("PowerERP: database migrated (%s)", config.masked(url))
    engine, database.engine = database.engine, None
    if engine is not None:
        engine.dispose()


def claim_scheduler(lock_path: str) -> IO[str] | None:
    """The open lock file when this worker takes the scheduler lock (keep it open for the worker's life: closing it
    frees the lock), else None after setting BACKUP_SCHEDULER=0 for this worker. BACKUP_SCHEDULER=0 already set:
    None, nothing taken."""
    if os.environ.get("BACKUP_SCHEDULER", "1") == "0":
        return None
    fcntl: Any = importlib.import_module("fcntl")  # Linux / macOS only, like gunicorn

    handle = open(lock_path, "a+")  # noqa: SIM115 - stays open while the worker lives
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        os.environ["BACKUP_SCHEDULER"] = "0"  # read by start_scheduler() when this worker builds the app
        return None
    return handle
