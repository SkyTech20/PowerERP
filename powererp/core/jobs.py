"""The periodic jobs of the ERP (container "jobs", docs/decisions/0042): the outbox dispatcher, the purge of the
idempotency keys and of the published outbox events. A job is a function run every `every` seconds.

    c.get("jobs").add("outbox.dispatch", dispatcher.run_once, every=15)

start() runs them in one daemon thread of the process that holds the scheduler (BACKUP_SCHEDULER, the gunicorn
worker with the scheduler lock: gunicorn.conf.py); BACKUP_SCHEDULER=0 (tests, the other workers) starts nothing:
the tests call run_due() themselves. A job that raises is logged and runs again at its next time; the thread never
dies. Each job is a platform job: it opens its own transactions, as the owner (database.as_owner()), and works on
every company.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from powererp import database

from . import clock, correlation

logger = logging.getLogger(__name__)

TICK = 5.0  # seconds between two looks at the due jobs


@dataclass
class Job:
    name: str
    run: Callable[[], Any]
    every: float  # seconds
    next_at: datetime | None = field(default=None)  # None: due now


class JobRunner:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def add(self, name: str, run: Callable[[], Any], every: float) -> None:
        if name in self.jobs:
            raise ValueError(f"jobs: {name!r} is registered already")
        self.jobs[name] = Job(name, run, every)

    def run_due(self, now: datetime | None = None) -> list[str]:
        """Run every job whose time has come (one at a time); returns their names."""
        at = now or clock.utcnow()
        ran = []
        with self._lock:
            for job in self.jobs.values():
                if job.next_at is not None and job.next_at > at:
                    continue
                job.next_at = at + timedelta(seconds=job.every)
                self.run(job.name)
                ran.append(job.name)
        return ran

    def run(self, name: str) -> Any:
        """Run one job now, under a correlation id of its own and as the owner of the tables (a platform job works on
        every company, which row-level security would hide from the application role: migration 0050); None when it
        raised (logged)."""
        job = self.jobs[name]
        with correlation.use() as cid, database.as_owner():
            try:
                return job.run()
            except Exception:  # never let a job stop the others
                logger.exception("PowerERP: the job %s failed (correlation %s)", name, cid)
                return None

    def _loop(self, stop: threading.Event, tick: float) -> None:
        while not stop.wait(tick):
            try:
                self.run_due()
            except Exception:  # never let the thread die
                logger.exception("PowerERP: the job runner failed")

    def start(self, tick: float = TICK) -> threading.Event | None:
        """Start the thread (daemon); returns the event that stops it. None when BACKUP_SCHEDULER=0."""
        if os.environ.get("BACKUP_SCHEDULER", "1") == "0" or not self.jobs:
            return None
        stop = threading.Event()
        threading.Thread(target=self._loop, args=(stop, tick), name="powererp-jobs", daemon=True).start()
        return stop
