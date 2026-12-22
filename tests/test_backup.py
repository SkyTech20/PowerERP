"""Administration > Backups: settings, manual and scheduled backups, rotation, access."""

import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from powererp.container import container_of

FAKE = Path(__file__).resolve().parent / "tools" / "fake_pg_dump.py"


@pytest.fixture
def backup(app):
    """The BackupService of the app (container "backups")."""
    return container_of(app).get("backups")


@pytest.fixture
def folder(tmp_path, monkeypatch, admin):
    monkeypatch.setenv("PG_DUMP", f"{sys.executable} {FAKE}")
    r = admin.put("/api/admin/backup", json={"enabled": False, "intervalHours": 24, "path": str(tmp_path), "keep": 3})
    assert r.status_code == 200, r.get_json()
    from powererp import settings as db

    db.set_setting("backup_status", "{}")
    return tmp_path


def test_settings_are_validated_and_saved(admin, folder):
    assert admin.put("/api/admin/backup", json={"intervalHours": 0}).get_json()["field"] == "intervalHours"
    assert admin.put("/api/admin/backup", json={"keep": "x"}).get_json() == {"error": "numeric", "field": "keep"}
    assert admin.put("/api/admin/backup", json={"path": ""}).get_json()["field"] == "path"
    r = admin.put("/api/admin/backup", json={"enabled": True, "intervalHours": "6", "keep": 10}).get_json()
    assert r["settings"] == {"enabled": True, "intervalHours": 6, "path": str(folder), "keep": 10}
    assert r["nextRun"]  # never backed up: due now


def test_manual_backup_writes_a_file_without_the_password_on_the_command_line(admin, folder):
    r = admin.post("/api/admin/backup/run")
    assert r.status_code == 200, r.get_json()
    st = r.get_json()
    name = st["status"]["lastFile"]
    assert st["files"][0]["name"] == name and not st["status"]["lastError"]
    content = (folder / name).read_text(encoding="utf-8")
    assert "--format=custom" in content and "powererp_test" in content
    args, pw = content.split("\nPGPASSWORD=")
    assert pw == "powererp" and "powererp:powererp@" not in args
    assert admin.get(f"/api/admin/backup/files/{name}").status_code == 200
    assert admin.get("/api/admin/backup/files/..%2Fsecrets.txt").status_code == 404


def test_only_the_last_backups_are_kept(admin, folder):
    for i in range(5):
        (folder / f"powererp-2026010{i + 1}-120000.dump").write_text("old")
    (folder / "notes.txt").write_text("not a backup")
    admin.post("/api/admin/backup/run")
    names = sorted(f.name for f in folder.iterdir())
    assert "notes.txt" in names
    dumps = [n for n in names if n.endswith(".dump")]
    assert len(dumps) == 3 and "powererp-20260105-120000.dump" in dumps and "powererp-20260101-120000.dump" not in dumps


def test_failed_backup_is_reported_and_leaves_no_file(admin, folder, monkeypatch):
    monkeypatch.setenv("FAKE_PG_DUMP_FAIL", "1")
    r = admin.post("/api/admin/backup/run")
    assert r.status_code == 500 and r.get_json()["error"] == "backup_failed"
    assert "connection refused" in admin.get("/api/admin/backup").get_json()["status"]["lastError"]
    assert not list(folder.iterdir())


def test_schedule_runs_when_due(admin, folder, backup):
    admin.put("/api/admin/backup", json={"enabled": True, "intervalHours": 2})
    assert backup.due()
    backup.run_backup("schedule")
    assert not backup.due()  # next one in 2 hours
    later = datetime.now(UTC) + timedelta(hours=2, minutes=1)
    assert backup.due(later)
    admin.put("/api/admin/backup", json={"enabled": False})
    assert not backup.due(later)


def test_scheduler_thread_makes_the_backup(admin, folder, backup, monkeypatch):
    admin.put("/api/admin/backup", json={"enabled": True, "intervalHours": 1})
    monkeypatch.setenv("BACKUP_SCHEDULER", "1")
    stop = backup.start_scheduler(every=0.2)
    try:
        for _ in range(50):  # the file is renamed before the status is saved: wait for both
            if any(f.suffix == ".dump" for f in folder.iterdir()) and backup.get_status().get("lastTrigger"):
                break
            time.sleep(0.1)
    finally:
        stop.set()
    assert any(f.suffix == ".dump" for f in folder.iterdir())
    assert backup.get_status()["lastTrigger"] == "schedule"


def test_only_administrators(app, admin):
    c = app.test_client()
    admin.post("/api/users", json={"username": "bob", "name": "Bob", "password": "Secret-123", "role": "user"})
    assert c.post("/api/auth/login", json={"username": "bob", "password": "Secret-123"}).status_code == 200
    assert c.get("/api/admin/backup").status_code == 403
    assert app.test_client().get("/api/admin/backup").status_code == 401


def test_no_transaction_stays_open_during_pg_dump(admin, folder, monkeypatch):
    """pg_dump can run for an hour: the request's transaction is ended before, and the settings / status are read in
    transactions of their own (no idle-in-transaction connection holding a lock on settings)."""
    import subprocess

    from conftest import TEST_DATABASE_URL
    from sqlalchemy import create_engine, text

    from powererp.config import database_url

    seen = {}
    real_run = subprocess.run
    probe = create_engine(database_url(TEST_DATABASE_URL))

    def run(cmd, **kw):
        with probe.connect() as con:
            seen["idle"] = con.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                    "AND state = 'idle in transaction' AND pid <> pg_backend_pid()"
                )
            ).scalar()
            seen["locks"] = con.execute(
                text(
                    "SELECT count(*) FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
                    "WHERE c.relname = 'settings' AND l.pid <> pg_backend_pid() "
                    "AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())"
                )
            ).scalar()
        return real_run(cmd, **kw)

    monkeypatch.setattr("powererp.modules.admin.backup.subprocess.run", run)
    try:
        r = admin.post("/api/admin/backup/run")
    finally:
        probe.dispose()
    assert r.status_code == 200, r.get_json()
    assert seen == {"idle": 0, "locks": 0}
    assert r.get_json()["status"]["lastFile"]  # the status written in its own transaction is read fresh


def test_a_download_is_kept_in_the_audit_log(admin, folder):
    name = admin.post("/api/admin/backup/run").get_json()["status"]["lastFile"]
    assert admin.get(f"/api/admin/backup/files/{name}").status_code == 200
    [e] = admin.get("/api/audit?event=backup_downloaded").get_json()["items"]
    assert (e["kind"], e["username"], e["record"], e["screen"]) == ("security", "admin", name, "admin.backups")
    assert admin.get("/api/admin/backup/files/powererp-20000101-000000.dump").status_code == 404
    assert admin.get("/api/audit?event=backup_downloaded").get_json()["total"] == 1  # a missing file: nothing kept


@pytest.mark.parametrize(
    "path",
    ["static", "static/backups", "powererp", ".", r"\\fileserver\share\erp", "//fileserver/share/erp"],
)
def test_folders_that_cannot_hold_backups(admin, folder, path):
    """static/ is served without a login; the ERP's own folder only through backups/; no network path."""
    from powererp.modules.admin.backup import ROOT

    where = path if path.startswith(("\\\\", "//")) else str(ROOT / path)
    r = admin.put("/api/admin/backup", json={"path": where})
    assert (r.status_code, r.get_json()) == (422, {"error": "folder_not_allowed", "field": "path"})


def test_the_erp_backups_folder_is_allowed():
    from powererp.modules.admin.backup import ROOT, folder_allowed

    assert folder_allowed(str(ROOT / "backups")) and folder_allowed(str(ROOT / "backups" / "daily"))
    assert not folder_allowed(str(ROOT / "static" / "x")) and not folder_allowed(str(ROOT))
    assert folder_allowed(str(ROOT.parent / "erp-backups"))  # outside the ERP's folder


def test_a_saved_folder_now_refused_is_reported_and_not_retried(admin, folder, backup):
    """A folder saved before it was refused: the run fails with folder_not_allowed, the status says so, and the
    schedule stops trying every minute until the folder is changed."""
    import json

    from powererp import settings as db
    from powererp.modules.admin.backup import ROOT

    refused = str(ROOT / "static" / "backups")
    db.set_setting("backup", json.dumps({"enabled": True, "intervalHours": 1, "path": refused, "keep": 3}))
    r = admin.post("/api/admin/backup/run")
    assert (r.status_code, r.get_json()["error"]) == (422, "folder_not_allowed")
    status = backup.get_status()
    assert status["lastErrorCode"] == "folder_not_allowed" and refused in status["lastError"]
    assert not backup.due()
    admin.put("/api/admin/backup", json={"path": str(folder)})  # an allowed folder: due again
    assert backup.due()


def test_backup_names_are_in_utc(admin, folder):
    from datetime import UTC, datetime

    before = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    name = admin.post("/api/admin/backup/run").get_json()["status"]["lastFile"]
    after = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    assert name[len("powererp-") : len("powererp-") + 13] in (before, after)
