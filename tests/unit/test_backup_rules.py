"""Unit tests of the backup rules (settings, schedule, file rotation, allowed folders), without the database nor
pg_dump: a BackupService on settings kept in a dict."""

from datetime import UTC, datetime

import pytest

from powererp.modules.admin.backup import ROOT, BackupError, BackupService, folder_allowed


def _service(saved=None):
    store = dict(saved or {})

    def get(key, default=None, own_transaction=False):
        return store.get(key, default)

    def put(key, value, own_transaction=False):
        store[key] = value

    return BackupService(get, put), store


@pytest.fixture
def folder(tmp_path):
    import json

    svc, _store = _service(
        {"backup": json.dumps({"enabled": True, "intervalHours": 24, "path": str(tmp_path), "keep": 2})}
    )
    return svc, tmp_path


def code_of(svc, p):
    with pytest.raises(BackupError) as e:
        svc.validate(p)
    return e.value.code, e.value.field, e.value.status


def test_settings_validation(folder):
    svc, tmp = folder
    assert svc.validate({"intervalHours": "1,5", "keep": "30", "enabled": "on"})["intervalHours"] == 1.5
    assert svc.validate({"intervalHours": "12"})["intervalHours"] == 12
    assert code_of(svc, {"intervalHours": "0"}) == ("out_of_range", "intervalHours", 400)
    assert code_of(svc, {"keep": "366"}) == ("out_of_range", "keep", 400)
    assert code_of(svc, {"keep": "many"}) == ("numeric", "keep", 400)
    assert code_of(svc, {"path": " "}) == ("required", "path", 400)
    new = tmp / "sub" / "dir"
    assert svc.validate({"path": str(new)})["path"] == str(new) and new.is_dir()  # created


def test_settings_are_saved(folder):
    svc, tmp = folder
    svc.save_settings({"keep": 5})
    assert svc.get_settings() == {"enabled": True, "intervalHours": 24, "path": str(tmp), "keep": 5}


def test_folders_refused():
    svc, _store = _service()
    for path in (str(ROOT / "static"), str(ROOT / "powererp" / "x"), str(ROOT), r"\\srv\share", "//srv/share"):
        assert code_of(svc, {"path": path}) == ("folder_not_allowed", "path", 400), path
    assert folder_allowed(str(ROOT / "backups" / "x"))


def test_errors_status():
    assert BackupError("backup_running").status == 409
    assert BackupError("pg_dump_missing").status == 500


def test_next_run():
    svc, _store = _service()
    on = {"enabled": True, "intervalHours": 6}
    assert svc.next_run({**on, "enabled": False}, {}) is None
    assert svc.next_run(on, {"lastSuccess": "2026-11-20T08:00:00+00:00"}) == "2026-11-20T14:00:00+00:00"
    assert datetime.fromisoformat(svc.next_run(on, {})) <= datetime.now(UTC)  # never ran: due now


def test_rotation_keeps_the_newest_backups_only(folder):
    svc, tmp = folder
    names = [f"powererp-2026112{d}-030000.dump" for d in range(4)]
    for n in names + ["notes.txt"]:
        (tmp / n).write_text("x", encoding="utf-8")
    settings = svc.get_settings()
    assert [f["name"] for f in svc.list_files(settings)] == names[::-1]
    assert svc.rotate(settings) == [names[1], names[0]]
    assert sorted(p.name for p in tmp.iterdir()) == sorted([names[2], names[3], "notes.txt"])  # others untouched


def test_only_backup_files_can_be_downloaded(folder):
    svc, tmp = folder
    (tmp / "powererp-20261120-030000.dump").write_text("x", encoding="utf-8")
    settings = svc.get_settings()
    assert svc.file_path("powererp-20261120-030000.dump", settings) is not None
    assert svc.file_path("../secret.dump", settings) is None
    assert svc.file_path("powererp-20261121-030000.dump", settings) is None  # not there


def test_status_and_schedule_read_committed_values():
    """The status is written in its own transaction, so it is always read in one too (never a stale copy of the
    request's session); the scheduler reads the settings the same way."""
    calls = []

    def get(key, default=None, own_transaction=False):
        calls.append((key, own_transaction))
        return default

    svc = BackupService(get, lambda *a, **k: None)
    svc.get_status()
    svc.due()
    assert ("backup_status", True) in calls and ("backup", True) in calls
    assert all(own for key, own in calls)
