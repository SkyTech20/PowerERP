"""A SaaS server starts on a new database (docs/decisions/0040 §16, wave 5 notes): no tenant exists at start-up, so
the start-up works on the platform's own company and the first administrator is the platform operator, signed in with
ERP_ADMIN_EMAIL. The app is built in a child process: create_app() replaces the process's database engine, which the
other tests of this process still use."""

import json
import os
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path

from conftest import TEMPLATE_NAME, TEST_DATABASE_URL, _maintenance_engine, _sqlstate
from sqlalchemy import text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent
OBJECT_IN_USE = "55006"

CHILD = textwrap.dedent(
    """
    import json
    from powererp.factory import create_app

    app = create_app()
    c = app.test_client()
    out = {"pages": [c.get(p).status_code for p in ("/", "/signup")]}
    h = {"X-Requested-With": "PowerERP"}
    r = c.post("/api/auth/login", json={"username": "operator@example.com", "password": "Operator-Pass-2026"}, headers=h)
    out["login"] = r.status_code
    out["settings"] = c.get("/api/platform/settings", headers=h).status_code
    print("RESULT " + json.dumps(out))
    """
)


def _new_database() -> str:
    """A copy of the run's migrated template: the tables, the first account and company, no user."""
    name = f"{make_url(TEST_DATABASE_URL).database}_s{uuid.uuid4().hex[:6]}"
    engine = _maintenance_engine()
    try:
        with engine.connect() as con:
            for attempt in range(40):
                try:
                    con.execute(text(f'CREATE DATABASE "{name}" TEMPLATE "{TEMPLATE_NAME}"'))
                    break
                except Exception as exc:
                    if _sqlstate(exc) != OBJECT_IN_USE or attempt == 39:
                        raise
                    time.sleep(0.25)
    finally:
        engine.dispose()
    return name


def _drop(name: str) -> None:
    engine = _maintenance_engine()
    try:
        with engine.connect() as con:
            con.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        engine.dispose()


def _start(name: str, **env: str) -> subprocess.CompletedProcess[str]:
    url = make_url(TEST_DATABASE_URL).set(database=name).render_as_string(hide_password=False)
    child_env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    child_env.pop("ERP_API_KEY", None)  # refused in SaaS mode (a warning only)
    child_env.update(
        {
            "DATABASE_URL": url,
            "ERP_TENANCY": "saas",
            "ERP_ADMIN_PASSWORD": "Operator-Pass-2026",
            "BACKUP_SCHEDULER": "0",
            **env,
        }
    )
    return subprocess.run(
        [sys.executable, "-c", CHILD], cwd=ROOT, env=child_env, capture_output=True, text=True, timeout=300
    )


def _result(proc: subprocess.CompletedProcess[str]) -> dict:
    assert proc.returncode == 0, proc.stderr[-3000:]
    line = next(x for x in proc.stdout.splitlines() if x.startswith("RESULT "))
    return json.loads(line[len("RESULT ") :])


def _users(name: str) -> list[tuple]:
    from sqlalchemy import create_engine

    from powererp.config import database_url

    url = make_url(str(database_url(TEST_DATABASE_URL))).set(database=name)
    engine = create_engine(url)
    try:
        with engine.connect() as con:
            return list(
                con.execute(
                    text("SELECT account_id, email, platform_role, email_verified_at IS NOT NULL FROM users")
                ).all()
            )
    finally:
        engine.dispose()


def test_a_saas_server_starts_on_a_new_database_with_its_platform_operator(database_for_tests):
    name = _new_database()
    try:
        out = _result(_start(name, ERP_ADMIN_EMAIL="operator@example.com"))
        assert out["pages"] == [200, 200]
        assert out["login"] == 200  # SaaS signs in with the verified e-mail only
        assert out["settings"] == 200  # the operator reaches Platform > Settings (mail, policies)
        assert _users(name) == [(1, "operator@example.com", "operator", True)]
        # a restart creates nobody else
        _result(_start(name, ERP_ADMIN_EMAIL="other@example.com"))
        assert len(_users(name)) == 1
    finally:
        _drop(name)


def test_without_erp_admin_email_a_saas_server_starts_and_says_how_to_create_the_operator(database_for_tests):
    name = _new_database()
    try:
        proc = _start(name, ERP_ADMIN_EMAIL="")
        out = _result(proc)
        assert out["pages"] == [200, 200]
        assert out["login"] == 401
        assert "ERP_ADMIN_EMAIL" in proc.stderr
        assert _users(name) == []
    finally:
        _drop(name)
