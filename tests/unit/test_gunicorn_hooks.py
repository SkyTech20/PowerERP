"""The gunicorn hooks of the Docker images (gunicorn.conf.py -> powererp.gunicorn_hooks): the master migrates once,
before the workers; one worker only runs the automatic backups. gunicorn itself does not run on Windows: the hooks
are tested with stand-ins for the database and for fcntl."""

import sys
import types
from pathlib import Path

import pytest

from powererp import database, gunicorn_hooks


class FakeEngine:
    disposed = False

    def dispose(self) -> None:
        self.disposed = True


class Log:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, msg: str, *args: object) -> None:
        self.lines.append(msg % args)


def test_the_master_migrates_then_keeps_no_connection(monkeypatch) -> None:
    calls = []
    engine = FakeEngine()

    def init(url=None, migrate=True):
        calls.append((url, migrate))
        database.engine = database.owner_engine = engine  # what database.init() leaves behind (no owner URL)
        return "postgresql+psycopg://erp:secret@db:5432/powererp"

    monkeypatch.setattr(database, "engine", database.engine)  # restored after the test
    monkeypatch.setattr(database, "owner_engine", database.owner_engine)
    monkeypatch.setattr(database, "init", init)
    log = Log()
    gunicorn_hooks.migrate(log)
    assert calls == [(None, True)]  # DATABASE_URL, with the migrations (under the start-up lock)
    assert engine.disposed and database.engine is None  # nothing shared with the forked workers
    assert database.owner_engine is None
    assert log.lines and "secret" not in log.lines[0]


def test_a_failed_migration_stops_the_start(monkeypatch) -> None:
    def init(url=None, migrate=True):
        raise RuntimeError("migration 0040 failed")

    monkeypatch.setattr(database, "init", init)
    with pytest.raises(RuntimeError):  # gunicorn's on_starting fails: the master exits, no worker loop
        gunicorn_hooks.migrate()


@pytest.fixture
def fake_fcntl(monkeypatch):
    """flock that lets one holder per path at a time, like the kernel's."""
    held: dict[str, object] = {}
    mod = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4)

    def flock(handle, flags):
        owner = held.get(handle.name)
        if owner is not None and owner is not handle and not owner.closed:
            raise BlockingIOError("locked")
        held[handle.name] = handle

    mod.flock = flock
    monkeypatch.setitem(sys.modules, "fcntl", mod)
    return mod


def test_one_worker_runs_the_scheduler(tmp_path: Path, monkeypatch, fake_fcntl) -> None:
    lock = str(tmp_path / "scheduler.lock")
    monkeypatch.setenv("BACKUP_SCHEDULER", "1")
    first = gunicorn_hooks.claim_scheduler(lock)
    assert first is not None and not first.closed
    import os

    assert os.environ["BACKUP_SCHEDULER"] == "1"
    second = gunicorn_hooks.claim_scheduler(lock)  # another worker: the lock is taken
    assert second is None and os.environ["BACKUP_SCHEDULER"] == "0"
    first.close()  # the first worker stops: its replacement takes the lock
    monkeypatch.setenv("BACKUP_SCHEDULER", "1")
    third = gunicorn_hooks.claim_scheduler(lock)
    assert third is not None
    third.close()


def test_scheduler_turned_off_takes_no_lock(tmp_path: Path, monkeypatch, fake_fcntl) -> None:
    monkeypatch.setenv("BACKUP_SCHEDULER", "0")
    assert gunicorn_hooks.claim_scheduler(str(tmp_path / "scheduler.lock")) is None
    assert not (tmp_path / "scheduler.lock").exists()


def test_the_config_file_calls_the_hooks(monkeypatch) -> None:
    """gunicorn.conf.py wires on_starting -> migrate and post_fork -> claim_scheduler (read as gunicorn does)."""
    conf = Path(__file__).resolve().parents[2] / "gunicorn.conf.py"
    ns: dict = {"__file__": str(conf)}
    exec(compile(conf.read_text(encoding="utf-8"), str(conf), "exec"), ns)
    seen = []
    monkeypatch.setattr(gunicorn_hooks, "migrate", lambda log=None: seen.append("migrate"))
    monkeypatch.setattr(gunicorn_hooks, "claim_scheduler", lambda path: seen.append(("claim", path)))
    server = types.SimpleNamespace(log=Log())
    ns["on_starting"](server)
    ns["post_fork"](server, types.SimpleNamespace(pid=1))
    assert seen == ["migrate", ("claim", ns["SCHEDULER_LOCK"])]
    assert ns["worker_class"] == "gthread" and ns["timeout"] >= 120
