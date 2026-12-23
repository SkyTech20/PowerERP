"""Unit tests of the user rules that need no database."""

import pytest

from powererp.modules.auth.service import AuthError, UserService, check_password, lockout, public, throttle


def test_user_payload_rules():
    row = UserService.from_payload({"username": " bob ", "name": "Bob", "role": "", "lang": "de", "active": "on"})
    assert row == {"username": "bob", "name": "Bob", "email": "", "role": "USER", "lang": "en", "active": True}
    kept = UserService.from_payload({"username": "other", "name": "B"}, existing={"username": "bob"})
    assert kept["username"] == "bob"  # the user name never changes
    for payload, field in (({"name": "x"}, "username"), ({"username": "x"}, "name")):
        with pytest.raises(AuthError) as e:
            UserService.from_payload(payload)
        assert e.value.field == field
    # the role is checked against the roles table when the user is saved (tests/test_permissions.py)


def test_a_change_keeps_the_fields_left_out():
    existing = {
        "username": "bob",
        "name": "Bob",
        "email": "b@x.example",
        "role": "SALES",
        "lang": "fr",
        "active": False,
    }
    row = UserService.from_payload({"name": "Robert"}, existing)
    assert row == {**existing, "name": "Robert"}  # role, e-mail, language and active kept (not reset)
    row = UserService.from_payload({"active": True, "email": ""}, existing)
    assert (row["active"], row["email"], row["role"]) == (True, "", "SALES")


def test_password_policy():
    check_password("Secret-123")
    for pw, code in (
        ("123456789", "password_short"),
        ("aaaaaaaaaaaa", "password_weak"),
        ("Jean.Tremblay", "password_weak"),
    ):
        with pytest.raises(AuthError) as e:
            check_password(pw, "current", username="jean.tremblay")
        assert (e.value.code, e.value.field) == (code, "current"), pw
    with pytest.raises(AuthError) as e:
        check_password("short")
    assert e.value.detail == "10"  # the minimum, for the screen


def test_lockout_and_throttle_settings(monkeypatch):
    assert lockout() == (5, 15) and throttle() == (20, 10)
    monkeypatch.setenv("ERP_LOGIN_IP_ATTEMPTS", "0")
    monkeypatch.setenv("ERP_LOGIN_IP_MINUTES", "x")
    assert throttle() == (0, 10)


def test_public_view_has_no_password_hash():
    row = {
        "id": 1,
        "username": "a",
        "name": "A",
        "email": "",
        "role": "USER",
        "lang": "fr",
        "active": 1,
        "password_hash": "x",
        "created_at": None,
        "last_login": None,
        "session_version": 3,
    }
    assert "password_hash" not in public(row) and public(row)["active"] is True
    assert "session_version" not in public(row)


def test_spreadsheet_cells_never_run_a_formula():
    from datetime import date

    from powererp.core.spreadsheet import cell, row

    for bad in ('=HYPERLINK("http://x")', "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=1"):
        assert cell(bad) == "'" + bad
    assert row(["ok", 12, None, date(2026, 1, 2), "a=b"]) == ["ok", 12, None, date(2026, 1, 2), "a=b"]


def test_audit_masks_every_secret():
    from powererp.modules.audit.service import mask

    sent = {"pwd": "a", "cPasswd": "b", "pin": "1234", "cPin": "9", "cShipping": "keep", "spinner": "keep"}
    assert mask(sent) == {
        **{k: "***" for k in ("pwd", "cPasswd", "pin", "cPin")},
        "cShipping": "keep",
        "spinner": "keep",
    }


def _owner_service(monkeypatch, calls: list[str]) -> UserService:
    """A UserService on a fake repository that records when the account row is locked and when the owner is read."""
    from unittest.mock import MagicMock

    from powererp import config, database
    from powererp.core import tenant

    monkeypatch.setattr(config, "is_saas", lambda: True)
    monkeypatch.setattr(database, "current", lambda: MagicMock())
    monkeypatch.setattr(tenant, "account_id", lambda: 7)
    repo = MagicMock()
    repo.get.return_value = {
        "id": 3,
        "account_id": 7,
        "deleted_at": None,
        "all_companies": True,
        "username": "marie",
        "name": "Marie",
        "email": "marie@example.com",
        "role": "ADMIN",
        "lang": "fr",
        "active": True,
        "is_admin": True,
        "has_password": True,
    }
    repo.count_admins.return_value = 1
    repo.lock_account.side_effect = lambda s, account: calls.append(f"lock {account}")

    def owner(account: int) -> int:
        calls.append(f"owner {account}")
        return 3

    return UserService(repo, owner=owner)


def test_update_and_delete_lock_the_account_before_reading_the_owner(monkeypatch):
    """A concurrent owner transfer locks the same account row: the owner is read only once the row is held."""
    calls: list[str] = []
    users = _owner_service(monkeypatch, calls)
    with pytest.raises(AuthError) as err:
        users.update(3, {"password": "Another-pw-2027"}, me_id=9)
    assert (err.value.code, err.value.field) == ("owner_protected", "password")
    assert calls[:2] == ["lock 7", "owner 7"]
    calls.clear()
    with pytest.raises(AuthError) as err:
        users.delete(3, me_id=9)
    assert err.value.code == "owner_protected"
    assert calls[:2] == ["lock 7", "owner 7"]
