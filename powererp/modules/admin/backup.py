"""Database backups: pg_dump on a schedule, kept in a folder, the oldest removed beyond a number of copies.

Settings (Administration > Backups, stored in the settings table as JSON under "backup"):
  enabled        run the scheduled backups
  intervalHours  hours between two backups (1 to 720)
  path           folder of the backup files (created when missing). Refused (422 folder_not_allowed): a network
                 path (\\\\server\\share, //server/share), and any folder inside the ERP's own folder except its
                 backups/ folder (the static/ folder is served to the browser: a backup there could be downloaded
                 without a login). docs/decisions/0014.
  keep           number of backup files kept; older powererp-*.dump files of that folder are deleted

A backup is `pg_dump --format=custom` of the whole database into powererp-YYYYMMDD-HHMMSS.dump (written to a
.part file, then renamed, so a half-written file is never taken for a backup). Restore it with:
  pg_restore --clean --if-exists --no-owner -d <database> powererp-YYYYMMDD-HHMMSS.dump

BackupService (container "backups") holds the work; the routes are in __init__.py. The scheduler is a thread of the
ERP that wakes up every minute. When several ERP processes share the database, a PostgreSQL advisory lock makes sure
only one of them runs a backup at a time. The pg_dump command is PG_DUMP (default "pg_dump"); the Docker image has
pg_dump 16.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

from sqlalchemy import text

from powererp import database
from powererp.core import clock
from powererp.core.errors import AppError

logger = logging.getLogger(__name__)

PREFIX = "powererp-"
FILE_RE = re.compile(r"^powererp-\d{8}-\d{6}\.dump$")
LOCK_KEY = 784211  # advisory lock id of the backup job
ROOT = Path(__file__).resolve().parents[3]  # the ERP's folder
Row = dict[str, Any]
GetSetting = Callable[..., Any]
SetSetting = Callable[..., None]


class BackupError(AppError):
    """409 while another backup runs, 500 when pg_dump fails, 422 for the settings."""

    def __init__(self, code: str, field: str | None = None, detail: str | None = None):
        status = 409 if code == "backup_running" else 500 if code in ("backup_failed", "pg_dump_missing") else 422
        super().__init__(code, field=field, status=status, detail=detail)


def _now() -> datetime:
    return clock.utcnow().replace(microsecond=0)


def folder_allowed(path: str, root: Path = ROOT) -> bool:
    """A folder that may hold the backups: not a network path, and inside the ERP's folder only its backups/."""
    raw = path.strip()
    if raw.startswith(("\\\\", "//")):  # UNC (\\server\share, \\?\...) or //server/share
        return False
    resolved, base = Path(raw).resolve(), root.resolve()
    if resolved != base and base not in resolved.parents:
        return True
    own = base / "backups"
    return resolved == own or own in resolved.parents


class BackupService:
    def __init__(
        self,
        get_setting: GetSetting,
        set_setting: SetSetting,
        root: Path = ROOT,
        default_path: str | None = None,
    ):
        """get_setting(key, own_transaction=...) / set_setting(key, value, own_transaction=...): the settings table
        (powererp.settings); root: the ERP's folder (see folder_allowed)."""
        self._get, self._set, self.root = get_setting, set_setting, root
        self.defaults: Row = {
            "enabled": False,
            "intervalHours": 24,
            "path": default_path or os.environ.get("BACKUP_DIR", "backups"),
            "keep": 7,
        }
        self._run_lock = threading.Lock()

    # -------------------------------------------------------------- settings and status
    def get_settings(self, own_transaction: bool = False) -> Row:
        """The backup settings. own_transaction=True: the committed value, read in a short transaction of its own (a
        backup never keeps the request's transaction open, nor a lock on the settings table, during pg_dump)."""
        try:
            saved = json.loads(self._get("backup", own_transaction=own_transaction) or "{}")
        except ValueError:
            saved = {}
        return {**self.defaults, **{k: v for k, v in saved.items() if k in self.defaults}}

    def validate(self, p: Row) -> Row:
        """Clean settings from a payload; raises BackupError(code, field)."""
        out = dict(self.get_settings())
        if "enabled" in p:
            out["enabled"] = p["enabled"] in (True, 1, "1", "true", "on")
        for field, lo, hi, cast in (("intervalHours", 1, 720, float), ("keep", 1, 365, int)):
            if field in p:
                try:
                    v = cast(str(p[field]).replace(",", ".").strip())
                except ValueError:
                    raise BackupError("numeric", field) from None
                if not lo <= v <= hi:
                    raise BackupError("out_of_range", field, f"{lo}-{hi}")
                out[field] = int(v) if float(v).is_integer() else v
        if "path" in p:
            path = str(p["path"] or "").strip()
            if not path:
                raise BackupError("required", "path")
            out["path"] = path
        self.check_folder(out["path"])
        return out

    def save_settings(self, p: Row) -> Row:
        settings = self.validate(p)
        self._set("backup", json.dumps(settings))
        return settings

    def get_status(self) -> Row:
        """The result of the last backup. Always read fresh, in its own transaction: it is written in one of its own
        (_set_status), which the request's session would not see (its cached copy stays the old value)."""
        try:
            return dict(json.loads(self._get("backup_status", own_transaction=True) or "{}"))
        except ValueError:
            return {}

    def _set_status(self, **kw: Any) -> Row:
        status = {**self.get_status(), **kw}
        # its own transaction: the result of a backup is kept even when the request that ran it fails
        self._set("backup_status", json.dumps(status), own_transaction=True)
        return status

    def next_run(self, settings: Row | None = None, status: Row | None = None) -> str | None:
        """When the next scheduled backup is due (ISO, UTC), or None when the schedule is off."""
        settings = settings or self.get_settings()
        if not settings["enabled"]:
            return None
        status = self.get_status() if status is None else status
        last = status.get("lastSuccess")
        if not last:
            return _now().isoformat(timespec="seconds")
        return (datetime.fromisoformat(last) + timedelta(hours=float(settings["intervalHours"]))).isoformat(
            timespec="seconds"
        )

    def state(self) -> Row:
        """What the screen shows: settings, last result, next run and the backup files."""
        settings, status = self.get_settings(), self.get_status()
        return {
            "settings": settings,
            "status": status,
            "nextRun": self.next_run(settings, status),
            "files": self.list_files(settings),
        }

    # -------------------------------------------------------------- files
    def check_folder(self, path: str) -> Path:
        if not folder_allowed(path, self.root):
            raise BackupError("folder_not_allowed", "path")
        folder = Path(path)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".powererp-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as e:
            raise BackupError("folder_not_writable", "path", str(e)) from e
        return folder

    def list_files(self, settings: Row | None = None) -> list[Row]:
        """The backup files of the folder, newest first."""
        folder = Path((settings or self.get_settings())["path"])
        if not folder.is_dir():
            return []
        files = [f for f in folder.iterdir() if f.is_file() and FILE_RE.match(f.name)]
        files.sort(key=lambda f: f.name, reverse=True)  # the name holds the date
        return [
            {
                "name": f.name,
                "size": f.stat().st_size,
                "date": datetime.fromtimestamp(f.stat().st_mtime, UTC).isoformat(timespec="seconds"),
            }
            for f in files
        ]

    def file_path(self, name: str, settings: Row | None = None) -> Path | None:
        """A backup file of the folder (by its name only), or None."""
        if not FILE_RE.match(name or ""):
            return None
        path = Path((settings or self.get_settings())["path"]) / name
        return path if path.is_file() else None

    def rotate(self, settings: Row) -> list[str]:
        """Delete the oldest backup files beyond `keep` (only files named like a backup)."""
        removed = []
        for f in self.list_files(settings)[int(settings["keep"]) :]:
            try:
                (Path(settings["path"]) / f["name"]).unlink()
                removed.append(f["name"])
            except OSError as e:
                logger.warning("backup: cannot delete %s: %s", f["name"], e)
        return removed

    # -------------------------------------------------------------- running pg_dump
    @staticmethod
    def _pg_dump_command() -> list[str]:
        raw = os.environ.get("PG_DUMP", "pg_dump")
        return [p.strip('"') for p in shlex.split(raw, posix=(os.name != "nt"))]

    @staticmethod
    def _libpq_target() -> tuple[str, str]:
        """(URL without password, password) of the ERP database, for pg_dump: the owner's connection
        (ERP_OWNER_DATABASE_URL; the application role sees one company at a time under row-level security)."""
        assert database.owner_engine is not None
        url = database.owner_engine.url
        parts = urlsplit(url.render_as_string(hide_password=False).replace("postgresql+psycopg://", "postgresql://"))
        password = unquote(parts.password or "")
        host = parts.hostname or ""
        user = unquote(parts.username) + "@" if parts.username else ""
        netloc = user + host + (f":{parts.port}" if parts.port else "")
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, "")), password

    def run_backup(self, trigger: str = "manual") -> Row:
        """Write one backup now and apply the rotation. Returns the status. Raises BackupError on failure."""
        if not self._run_lock.acquire(blocking=False):
            raise BackupError("backup_running")
        try:
            assert database.owner_engine is not None
            # autocommit: the advisory lock is held by the connection, with no transaction left open during pg_dump
            with database.owner_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as con:
                got = con.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar()
                if not got:
                    raise BackupError("backup_running")
                try:
                    return self._run(trigger)
                finally:
                    con.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
                    con.commit()
        finally:
            self._run_lock.release()

    def _run(self, trigger: str) -> Row:
        settings = self.get_settings(own_transaction=True)
        started = _now()
        try:
            folder = self.check_folder(settings["path"])
        except BackupError as e:  # e.g. a folder saved before it was refused: shown on the screen, not retried
            self._fail(trigger, started, f"{e.code}: {settings['path']}", code=e.code, path=settings["path"])
            raise
        # the time in UTC: the names sort in the order of the backups (rotation), also across a change of hour (DST)
        name = f"{PREFIX}{started.strftime('%Y%m%d-%H%M%S')}.dump"
        target, part = folder / name, folder / (name + ".part")
        url, password = self._libpq_target()
        cmd = self._pg_dump_command() + ["--format=custom", "--no-owner", f"--file={part}", f"--dbname={url}"]
        env = {**os.environ, "PGPASSWORD": password}
        try:
            res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)
        except FileNotFoundError:
            self._fail(trigger, started, "pg_dump not found (PG_DUMP)")
            raise BackupError("pg_dump_missing") from None
        except subprocess.TimeoutExpired:
            part.unlink(missing_ok=True)
            self._fail(trigger, started, "timeout")
            raise BackupError("backup_failed", detail="timeout") from None
        if res.returncode != 0 or not part.is_file():
            part.unlink(missing_ok=True)
            msg = (res.stderr or res.stdout or f"exit {res.returncode}").strip()[-500:]
            self._fail(trigger, started, msg)
            raise BackupError("backup_failed", detail=msg)
        part.replace(target)
        removed = self.rotate(settings)
        logger.info("backup: %s written (%s), %d old file(s) removed", name, trigger, len(removed))
        return self._set_status(
            lastRun=started.isoformat(timespec="seconds"),
            lastSuccess=started.isoformat(timespec="seconds"),
            lastFile=name,
            lastSize=target.stat().st_size,
            lastError="",
            lastErrorCode="",
            lastErrorPath="",
            lastTrigger=trigger,
            removed=removed,
        )

    def _fail(self, trigger: str, started: datetime, msg: str, code: str = "", path: str = "") -> None:
        logger.error("backup failed (%s): %s", trigger, msg)
        self._set_status(
            lastRun=started.isoformat(timespec="seconds"),
            lastError=msg,
            lastErrorCode=code,
            lastErrorPath=path,
            lastTrigger=trigger,
        )

    # -------------------------------------------------------------- scheduler
    def due(self, now: datetime | None = None) -> bool:
        """A scheduled backup is due. Not while the saved folder is refused (folder_not_allowed): retrying every
        minute would only repeat the error, until the folder is changed in the settings."""
        settings, status = self.get_settings(own_transaction=True), self.get_status()
        if status.get("lastErrorCode") == "folder_not_allowed" and status.get("lastErrorPath") == settings["path"]:
            return False
        nxt = self.next_run(settings, status)
        return nxt is not None and (now or _now()) >= datetime.fromisoformat(nxt)

    def _loop(self, stop: threading.Event, every: float) -> None:
        while not stop.wait(every):
            try:
                if self.due():
                    self.run_backup("schedule")
            except BackupError as e:
                if e.code != "backup_running":
                    logger.warning("scheduled backup: %s %s", e.code, e.detail or "")
            except Exception:  # never let the thread die
                logger.exception("scheduled backup")

    def start_scheduler(self, every: float = 60) -> threading.Event | None:
        """Start the scheduler thread (daemon); returns the event that stops it. BACKUP_SCHEDULER=0 turns it off
        (tests, the gunicorn workers that do not hold the scheduler lock: gunicorn.conf.py)."""
        if os.environ.get("BACKUP_SCHEDULER", "1") == "0":
            return None
        stop = threading.Event()
        th = threading.Thread(target=self._loop, args=(stop, every), name="powererp-backup", daemon=True)
        th.start()
        return stop


__all__ = ["BackupError", "BackupService", "FILE_RE", "folder_allowed"]
