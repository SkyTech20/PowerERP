"""gunicorn settings of the Docker images (gunicorn reads this file from the working directory, /app).

    gunicorn app:app

Environment:
    PORT                 port (default 5050), on every interface of the container
    WEB_CONCURRENCY      worker processes (default 2)
    GUNICORN_THREADS     threads per worker (default 4)
    GUNICORN_TIMEOUT     seconds before a silent worker is restarted (default 120: a manual backup runs pg_dump
                         inside the request; the migrations do not count, they run in the master)
    BACKUP_SCHEDULER     0 turns the automatic backups off

Start: the master runs the database migrations once, before any worker (on_starting, powererp.gunicorn_hooks.migrate,
under the start-up advisory lock): a long upgrade is never cut by the worker timeout. A migration that fails stops
gunicorn (the container restarts and tries again, the log says why) instead of a loop of workers dying half-way.
Then every worker builds the app (create_app): the schema is already at head, and the secret key, the first
administrator and the seed run under the same lock, one worker at a time (docs/decisions/0006).
The thread of the automatic backups runs in one worker only (post_fork, powererp.gunicorn_hooks.claim_scheduler):
the worker holding the file lock keeps it while it lives; the others start with BACKUP_SCHEDULER=0. When that worker
stops, the kernel frees the lock and the worker gunicorn starts in its place takes it.
"""

from __future__ import annotations

import os
import sys
from typing import IO, Any

bind = f"0.0.0.0:{os.environ.get('PORT', '5050')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
accesslog = "-"
errorlog = "-"
worker_tmp_dir = "/dev/shm"  # the heartbeat files of the workers: memory, not the container's disk

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEDULER_LOCK = os.environ.get("BACKUP_SCHEDULER_LOCK", "/tmp/powererp-backup-scheduler.lock")
_scheduler_lock: IO[str] | None = None  # kept open for the life of the worker that runs the scheduler


def _hooks() -> Any:
    if HERE not in sys.path:  # the config file may be read before gunicorn puts the working directory on the path
        sys.path.insert(0, HERE)
    from powererp import gunicorn_hooks

    return gunicorn_hooks


def on_starting(server: Any) -> None:
    """In the master, once, before the workers: the migrations (DATABASE_URL)."""
    _hooks().migrate(server.log)


def post_fork(server: Any, worker: Any) -> None:
    """In each new worker, before it loads the app: only the holder of the file lock starts the backup thread."""
    global _scheduler_lock
    _scheduler_lock = _hooks().claim_scheduler(SCHEDULER_LOCK)
    if _scheduler_lock is not None:
        server.log.info("worker %s runs the automatic backups", worker.pid)
