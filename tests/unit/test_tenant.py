"""The tenant context (docs/decisions/0038 §2): which company / branch a caller works in, and the rules that keep
every repository on it. No database: choose() is a pure function, the rest is monkeypatched."""

import re
from pathlib import Path

import pytest
from flask import Flask, g

from powererp import config
from powererp.core import tenant
from powererp.core.errors import AppError
from powererp.core.tenant import Allowed, BranchInfo, CompanyInfo, NoTenant, Tenant, choose

ROOT = Path(__file__).resolve().parents[2]

# Account 1: company 10 (main branch 100, branch 101, inactive branch 102, branch 103 with its own time zone),
# company 20 (main branch 200, branch 201).
B100 = BranchInfo(100, 10, is_main=True)
B101 = BranchInfo(101, 10)
B102 = BranchInfo(102, 10, active=False)
B103 = BranchInfo(103, 10, timezone="America/Vancouver")
B200 = BranchInfo(200, 20, is_main=True)
B201 = BranchInfo(201, 20)
C10 = CompanyInfo(10, (B100, B101, B102, B103), timezone="America/Toronto")
C20 = CompanyInfo(20, (B200, B201), timezone="America/Halifax")


def admin(default_branch=None):
    """A user with all_companies: every company and branch of the account."""
    return Allowed(account_id=1, companies=(C10, C20), default_branch_id=default_branch)


def sub_user(default_branch=None):
    """A sub-user of company 20 only, branch 201 only."""
    return Allowed(
        account_id=1,
        companies=(CompanyInfo(20, (B201,), all_branches=False, timezone="America/Halifax"),),
        default_branch_id=default_branch,
    )


def code_of(call):
    with pytest.raises(AppError) as err:
        call()
    return err.value.code, err.value.status


# ---------------------------------------------------------------- choose(): no headers


def test_no_header_takes_the_main_branch_of_the_first_company():
    t = choose(admin())
    assert t == Tenant(1, 10, 100, None, "America/Toronto")


def test_no_header_takes_the_default_branch_while_allowed_and_active():
    assert choose(admin(default_branch=201)).branch_id == 201
    assert choose(admin(default_branch=201)).company_id == 20
    assert choose(admin(default_branch=102)).branch_id == 100  # inactive now: back to the first allowed one
    assert choose(sub_user(default_branch=100)).branch_id == 201  # no longer allowed: never trusted


def test_a_sub_user_gets_only_its_branches():
    t = choose(sub_user())
    assert (t.company_id, t.branch_id, t.branch_ids) == (20, 201, (201,))


def test_branch_time_zone_wins_over_the_company():
    assert choose(admin(), 10, 103).timezone == "America/Vancouver"
    assert choose(admin(), 20).timezone == "America/Halifax"


def test_an_agent_key_starts_in_its_company():
    key = Allowed(account_id=1, companies=(C10, C20), default_company_id=20)
    assert (choose(key).company_id, choose(key).branch_id) == (20, 200)
    key_branch = Allowed(account_id=1, companies=(C10, C20), default_company_id=20, default_branch_id=201)
    assert choose(key_branch).branch_id == 201
    assert choose(key, 10).branch_id == 100  # it may switch to any company of its account


def test_no_main_branch_allowed_takes_the_first_active_one():
    c = CompanyInfo(10, (BranchInfo(100, 10, active=False, is_main=True), B101, B103))
    assert choose(Allowed(1, (c,))).branch_id == 101


# ---------------------------------------------------------------- choose(): headers


def test_headers_pick_the_company_and_branch():
    assert choose(admin(), 20, 201).branch_id == 201
    assert choose(admin(), None, 201).company_id == 20  # the branch tells the company
    assert choose(admin(), 20).branch_id == 200
    assert choose(admin(default_branch=101), 10).branch_id == 101  # the default when it is in that company


def test_header_outside_the_allowed_list_is_context_forbidden():
    forbidden = ("context_forbidden", 403)
    assert code_of(lambda: choose(admin(), 99)) == forbidden  # another account's company
    assert code_of(lambda: choose(admin(), None, 999)) == forbidden  # another account's branch
    assert code_of(lambda: choose(admin(), 10, 201)) == forbidden  # a branch of another company
    assert code_of(lambda: choose(admin(), 10, 102)) == forbidden  # an inactive branch
    assert code_of(lambda: choose(sub_user(), 10)) == forbidden  # a company not listed for the sub-user
    assert code_of(lambda: choose(sub_user(), 20, 200)) == forbidden  # a branch not listed
    assert code_of(lambda: choose(sub_user(), None, 100)) == forbidden


def test_nothing_allowed_and_active_is_no_branch():
    assert code_of(lambda: choose(Allowed(1, ()))) == ("no_branch", 403)
    only_inactive = CompanyInfo(10, (B102,), all_branches=False)
    assert code_of(lambda: choose(Allowed(1, (only_inactive,)))) == ("no_branch", 403)
    assert code_of(lambda: choose(Allowed(1, (only_inactive,)), 10)) == ("no_branch", 403)
    # a sub-user whose only listed branch was deleted: no row left, all_branches false -> fails closed
    assert code_of(lambda: choose(Allowed(1, (CompanyInfo(10, (), all_branches=False),)))) == ("no_branch", 403)


# ---------------------------------------------------------------- the request


@pytest.fixture
def flask_app():
    return Flask("tenant-test")


def test_request_headers_are_checked_against_the_caller(flask_app, monkeypatch):
    monkeypatch.setattr(tenant, "allowed_for_user", lambda uid: sub_user())
    with flask_app.test_request_context(headers={"X-Company": "20", "X-Branch": "201"}):
        g._erp_user = {"id": 7}
        assert tenant.current().branch_id == 201
        assert tenant.company_id() == 20 and tenant.branch_ids() == (201,)
    with flask_app.test_request_context(headers={"X-Company": "10"}):
        g._erp_user = {"id": 7}
        assert code_of(tenant.current) == ("context_forbidden", 403)
    with flask_app.test_request_context(headers={"X-Branch": "abc"}):
        g._erp_user = {"id": 7}
        assert code_of(tenant.current) == ("context_forbidden", 403)


def test_an_agent_key_request_uses_the_key(flask_app, monkeypatch):
    seen = []
    monkeypatch.setattr(tenant, "allowed_for_key", lambda kid: seen.append(kid) or admin())
    with flask_app.test_request_context():
        g._erp_agent, g._erp_user = {"id": 3}, None
        assert tenant.current().company_id == 10
    assert seen == [3]


def test_no_branch_is_optional_for_the_account_routes(flask_app, monkeypatch):
    monkeypatch.setattr(tenant, "allowed_for_user", lambda uid: Allowed(1, ()))
    with flask_app.test_request_context():
        g._erp_user = {"id": 7}
        assert tenant.resolve_request(require_branch=False) is None
        assert code_of(tenant.current) == ("no_branch", 403)
        assert tenant.peek() is None  # the business clock falls back to ERP_TIMEZONE


def test_no_caller_single_uses_the_default_and_ignores_headers(flask_app, monkeypatch):
    default = Tenant(1, 10, 100, None)
    monkeypatch.setattr(tenant, "single_default", lambda: default)
    monkeypatch.delenv("ERP_TENANCY", raising=False)
    with flask_app.test_request_context(headers={"X-Company": "20"}):
        assert tenant.current() == default


def test_no_caller_in_saas_has_no_tenant(flask_app, monkeypatch):
    monkeypatch.setenv("ERP_TENANCY", "saas")
    monkeypatch.setattr(tenant, "single_default", lambda: pytest.fail("never a default company in SaaS"))
    with flask_app.test_request_context():
        with pytest.raises(NoTenant):
            tenant.current()
    with flask_app.test_request_context(headers={"X-API-Key": "k"}), pytest.raises(NoTenant):
        g._erp_user = None  # the ERP_API_KEY: no caller (the guard refuses it in SaaS mode)
        tenant.company_id()


def test_an_unchecked_session_is_never_trusted(flask_app, monkeypatch):
    monkeypatch.setenv("ERP_TENANCY", "saas")
    flask_app.secret_key = "x"
    with flask_app.test_request_context():
        from flask import session

        session["uid"] = 7  # a cookie the guard did not check (open path)
        with pytest.raises(NoTenant):
            tenant.current()


def test_switch_checks_the_list_and_inactive_branches(flask_app, monkeypatch):
    monkeypatch.setattr(tenant, "allowed_for_user", lambda uid: admin(default_branch=101))
    with flask_app.test_request_context():
        g._erp_user = {"id": 7}
        assert tenant.current().branch_id == 101
        assert tenant.switch(20).branch_id == 200  # the default branch of another company does not apply
        assert tenant.current().branch_id == 200
        assert code_of(lambda: tenant.switch(10, 102)) == ("inactive", 409)
        assert code_of(lambda: tenant.switch(99)) == ("context_forbidden", 403)


# ---------------------------------------------------------------- outside a request


def test_outside_a_request_saas_raises_and_single_uses_the_default(monkeypatch):
    monkeypatch.setenv("ERP_TENANCY", "saas")
    with pytest.raises(NoTenant):
        tenant.current()
    monkeypatch.setenv("ERP_TENANCY", "single")
    default = Tenant(1, 10, 100, None)
    monkeypatch.setattr(tenant, "single_default", lambda: default)
    assert tenant.current() == default


def test_use_sets_the_tenant_for_the_block_only(monkeypatch):
    monkeypatch.setenv("ERP_TENANCY", "saas")
    monkeypatch.setattr(tenant, "allowed_for_company", lambda cid: Allowed(1, (C10, C20), default_company_id=cid))
    with tenant.use(20) as t:
        assert (tenant.company_id(), tenant.branch_id(), t.timezone) == (20, 200, "America/Halifax")
        with tenant.use(10, 103):
            assert tenant.branch_id() == 103
        assert tenant.company_id() == 20
    with pytest.raises(NoTenant):
        tenant.current()
    with pytest.raises(AppError), tenant.use(10, 201):  # a branch of another company
        pass


def test_a_use_outside_a_request_does_not_leak_into_it(flask_app, monkeypatch):
    monkeypatch.setattr(tenant, "allowed_for_user", lambda uid: sub_user())
    with tenant.use(Tenant(1, 10, 100, None)):
        with flask_app.test_request_context():
            g._erp_user = {"id": 7}
            assert tenant.company_id() == 20  # the request's caller, not the test's use()
            with tenant.use(Tenant(1, 20, 201, (201,))):  # a use() inside the request is the request's
                assert tenant.branch_id() == 201
        assert tenant.company_id() == 10


def test_scope_helpers():
    from sqlalchemy import BigInteger, Column, MetaData, Table

    t = Table("x", MetaData(), Column("company_id", BigInteger), Column("branch_id", BigInteger))
    with tenant.use(Tenant(1, 10, 100, None)):
        assert [str(c) for c in tenant.scope(t)] == ["x.company_id = :company_id_1"]
        assert tenant.branch_scope(t) == []  # every branch: no filter
    with tenant.use(Tenant(1, 20, 201, (201,))):
        (cond,) = tenant.branch_scope(t)
        assert "x.branch_id IN" in str(cond)


def test_values_today_reads_the_tenant_time_zone(monkeypatch):
    from datetime import UTC, datetime

    from powererp.core import values

    monkeypatch.setattr(values, "_clock", lambda: datetime(2026, 12, 1, 6, 30, tzinfo=UTC))
    monkeypatch.setenv("ERP_TIMEZONE", "America/Toronto")
    assert values.today() == "2026-12-01"  # 01:30 in Toronto
    with tenant.use(Tenant(1, 10, 103, None, "America/Vancouver")):
        assert values.today() == "2026-11-30"  # 22:30 in Vancouver
    with tenant.use(Tenant(1, 10, 100, None, None)):
        assert values.today() == "2026-12-01"  # no zone set: ERP_TIMEZONE


def test_tenancy_setting(monkeypatch):
    monkeypatch.delenv("ERP_TENANCY", raising=False)
    assert config.tenancy() == "single" and not config.is_saas()
    monkeypatch.setenv("ERP_TENANCY", " SaaS ")
    assert config.is_saas()
    monkeypatch.setenv("ERP_TENANCY", "multi")
    with pytest.raises(ValueError):
        config.tenancy()


# ---------------------------------------------------------------- the code never picks a company itself

# "MAIN" left where it is not a company lookup: the key of the company_profile row inside each company (T4 removes
# it, docs/decisions/0038 §3)
MAIN_ALLOWED = {"powererp/modules/sales/company.py", "powererp/schemas.py"}


def _sources():
    for path in sorted((ROOT / "powererp").rglob("*.py")):
        yield path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8")


def test_no_main_company_literal_in_the_code():
    found = [
        f"{name}:{i}"
        for name, src in _sources()
        if name not in MAIN_ALLOWED
        for i, line in enumerate(src.splitlines(), 1)
        if re.search(r"""["']MAIN["']""", line)
    ]
    assert found == [], "a company is never chosen by its code: use powererp.core.tenant"


def test_company_id_is_never_called_with_an_argument():
    found = [
        f"{name}:{i}"
        for name, src in _sources()
        for i, line in enumerate(src.splitlines(), 1)
        if re.search(r"\b(company_id|account_id)\(\s*[^)\s]", line)
    ]
    assert found == [], "tenant.company_id() / account_id() take no argument"
