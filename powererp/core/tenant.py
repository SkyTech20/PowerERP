"""The tenant of the work being done: account, company and branch (docs/decisions/0038 §2).

Company is the isolation boundary: every repository gets the ids from here, never from a code or a fixed id.
    tenant.company_id()           the company of the request / job (no argument)
    tenant.scope(table)           [table.c.company_id == <company>]
    tenant.branch_scope(table)    [table.c.branch_id.in_(<allowed branches>)], [] when every branch is allowed
                                  (shared=True: the rows of no branch, the whole company's, too)
    tenant.account_id()           the account (users, roles, keys)
    with tenant.use(company_id):  a job, the sign-up, a seed or a test working on one company

Where the tenant comes from:
- inside a request: resolved once (then kept in flask.g) from who calls, `resolve_request()` (the guard calls it after
  authentication; the first tenant.current() of the request does it when the guard did not):
  - an Agent Key: its account, company and branch (null branch = the company's main one);
  - a logged-in user: the companies and branches the user may use (all of the account with `all_companies`, else
    those of user_companies / user_branches), the headers X-Company / X-Branch (ids) of the tab, else the user's
    default branch while still allowed, else the first allowed active branch;
  - no caller (ERP_API_KEY, the open paths): in single tenancy the first company and its main branch; in SaaS none
    (NoTenant).
  A header outside the allowed list: 403 context_forbidden; nothing allowed and active: 403 no_branch.
- `tenant.use(...)`: jobs, sign-up, seed, tests. It wins over the request's tenant only inside the same request.
- outside both: ERP_TENANCY=single gives the first company and its main branch (start-up seed, scripts, scheduler
  threads: one client per deployment); ERP_TENANCY=saas raises NoTenant, never a default company.

choose() is the decision itself, a pure function on what the caller may use (unit tests: tests/unit/test_tenant.py).

Row-level security (0038 §2): every transaction of a session begins with set_config('app.company_id', ...) of the
tenant known at that moment (known(): never resolves, never queries), and the tenant is applied at once to the open
transaction when it changes (resolve_request(), switch(), use() and its end, the single-tenant default when first
found). Single tenancy sets it too (the request's tenant, else the first company): a single-client deployment that
connects as the owner bypasses the policies, one that connects as powererp_app works the same.
"""

from __future__ import annotations

import weakref
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Any

from flask import g, has_request_context, request, session
from sqlalchemy import ColumnElement, Engine, or_, select
from sqlalchemy.sql import FromClause

from .. import config, database
from .errors import AppError

COMPANY_HEADER = "X-Company"
BRANCH_HEADER = "X-Branch"


class NoTenant(RuntimeError):
    """No tenant is set: a request without a caller in SaaS mode, or a job outside tenant.use(). Never a default
    company in SaaS."""


@dataclass(frozen=True)
class Tenant:
    account_id: int
    company_id: int
    branch_id: int | None
    branch_ids: tuple[int, ...] | None  # the branches of the company the caller may use; None = every one
    timezone: str | None = None  # IANA: the branch's, else the company's; None = ERP_TIMEZONE


@dataclass(frozen=True)
class BranchInfo:
    id: int
    company_id: int
    active: bool = True
    is_main: bool = False
    timezone: str | None = None


@dataclass(frozen=True)
class CompanyInfo:
    id: int
    branches: tuple[BranchInfo, ...]  # the branches the caller may use (inactive ones too: their documents stay)
    all_branches: bool = True  # every branch of the company (branch_scope adds no filter)
    timezone: str | None = None


@dataclass(frozen=True)
class Allowed:
    """What a caller may use: the active companies (in id order) of its account it may work in."""

    account_id: int
    companies: tuple[CompanyInfo, ...]
    default_branch_id: int | None = None
    default_company_id: int | None = None


def _forbidden() -> AppError:
    return AppError("context_forbidden", status=403)


def _no_branch() -> AppError:
    return AppError("no_branch", status=403)


def _first_branch(company: CompanyInfo) -> BranchInfo | None:
    """The main branch when the caller may use it and it is active, else the first allowed active branch."""
    active = [b for b in company.branches if b.active]
    main = [b for b in active if b.is_main]
    return (main or active)[0] if active else None


def _tenant(allowed: Allowed, company: CompanyInfo, branch: BranchInfo) -> Tenant:
    return Tenant(
        account_id=allowed.account_id,
        company_id=company.id,
        branch_id=branch.id,
        branch_ids=None if company.all_branches else tuple(b.id for b in company.branches),
        timezone=branch.timezone or company.timezone,
    )


def choose(allowed: Allowed, company_id: int | None = None, branch_id: int | None = None) -> Tenant:
    """The tenant of a caller for the company / branch asked (the headers; None = not sent).

    A company or branch outside `allowed` (another account's, a company not listed for a sub-user, a branch of
    another company, an inactive branch): AppError 403 context_forbidden. Nothing allowed and active: 403 no_branch.
    """
    companies = {c.id: c for c in allowed.companies}
    if company_id is not None and company_id not in companies:
        raise _forbidden()
    if branch_id is not None:
        for c in allowed.companies if company_id is None else [companies[company_id]]:
            for b in c.branches:
                if b.id == branch_id:
                    if not b.active:
                        raise _forbidden()
                    return _tenant(allowed, c, b)
        raise _forbidden()
    candidates = [companies[company_id]] if company_id is not None else list(allowed.companies)
    if allowed.default_branch_id is not None:  # the user's own choice, while still allowed
        for c in candidates:
            for b in c.branches:
                if b.id == allowed.default_branch_id and b.active:
                    return _tenant(allowed, c, b)
    if company_id is None and allowed.default_company_id in companies:  # an Agent Key's company
        c = companies[allowed.default_company_id]  # type: ignore[index]
        if (first := _first_branch(c)) is not None:
            return _tenant(allowed, c, first)
    for c in candidates:
        if (first := _first_branch(c)) is not None:
            return _tenant(allowed, c, first)
    raise _no_branch()


# ---------------------------------------------------------------- what a caller may use (database)


def _session() -> Any:
    """The session of the request / unit_of_work (it sees the rows written in it, e.g. the sign-up's company), or
    None outside both."""
    try:
        return database.current()
    except RuntimeError:
        return None


@contextmanager
def _reader() -> Iterator[Any]:
    s = _session()
    if s is not None:
        yield s
        return
    assert database.engine is not None, "database.init() first"
    with database.engine.connect() as con:
        yield con


def _companies(r: Any, account_id: int, only: dict[int, bool] | None, branch_lists: dict[int, set[int]]) -> tuple:
    """The active companies of the account (only: {company id: all branches} of a sub-user) with their branches."""
    from powererp.models import Branch, Company

    q = select(Company.id, Company.timezone).where(Company.account_id == account_id, Company.active.is_(True))
    if only is not None:
        if not only:
            return ()
        q = q.where(Company.id.in_(list(only)))
    rows = r.execute(q.order_by(Company.id)).all()
    if not rows:
        return ()
    ids = [row.id for row in rows]
    by_company: dict[int, list[BranchInfo]] = {cid: [] for cid in ids}
    for b in r.execute(
        select(Branch.id, Branch.company_id, Branch.active, Branch.is_main, Branch.timezone)
        .where(Branch.company_id.in_(ids))
        .order_by(Branch.company_id, Branch.id)
    ).all():
        every = only is None or only[b.company_id]
        if every or b.id in branch_lists.get(b.company_id, set()):
            by_company[b.company_id].append(BranchInfo(b.id, b.company_id, bool(b.active), bool(b.is_main), b.timezone))
    return tuple(
        CompanyInfo(
            id=row.id,
            branches=tuple(by_company[row.id]),
            all_branches=only is None or only[row.id],
            timezone=row.timezone,
        )
        for row in rows
    )


def allowed_for_user(user_id: int) -> Allowed | None:
    """What a user may use (docs/decisions/0038 §1), None when the user is gone. Not the companies where the user's
    seat is suspended (decision 0040 §4)."""
    from powererp.models import Company, User, UserBranch, UserCompany

    with _reader() as r:
        u = r.execute(
            select(User.account_id, User.all_companies, User.default_branch_id, User.deleted_at).where(
                User.id == user_id
            )
        ).first()
        if u is None or u.deleted_at is not None:
            return None
        only: dict[int, bool] | None = None
        lists: dict[int, set[int]] = {}
        if not u.all_companies:
            only = {
                row.company_id: bool(row.all_branches)
                for row in r.execute(
                    select(UserCompany.company_id, UserCompany.all_branches).where(
                        UserCompany.user_id == user_id, UserCompany.account_id == u.account_id
                    )
                )
            }
            for row in r.execute(
                select(UserBranch.company_id, UserBranch.branch_id).where(UserBranch.user_id == user_id)
            ):
                lists.setdefault(row.company_id, set()).add(row.branch_id)
        # a seat suspended over the plan's seats (decision 0040 §4): that company is not the user's any more
        suspended = set(
            r.scalars(
                select(UserCompany.company_id).where(
                    UserCompany.user_id == user_id,
                    UserCompany.account_id == u.account_id,
                    UserCompany.seat_state == "suspended",
                )
            )
        )
        if suspended:
            if only is None:
                only = {
                    int(cid): True
                    for cid in r.scalars(select(Company.id).where(Company.account_id == u.account_id))
                    if int(cid) not in suspended
                }
            else:
                only = {cid: every for cid, every in only.items() if cid not in suspended}
        return Allowed(
            account_id=int(u.account_id),
            companies=_companies(r, int(u.account_id), only, lists),
            default_branch_id=u.default_branch_id,
        )


def allowed_for_key(key_id: int) -> Allowed | None:
    """What an Agent Key may use: every company and branch of its account; its own company / branch by default."""
    from powererp.models import AgentKey

    with _reader() as r:
        k = r.execute(
            select(AgentKey.account_id, AgentKey.company_id, AgentKey.branch_id).where(AgentKey.id == key_id)
        ).first()
        if k is None:
            return None
        return Allowed(
            account_id=int(k.account_id),
            companies=_companies(r, int(k.account_id), None, {}),
            default_branch_id=k.branch_id,
            default_company_id=int(k.company_id),
        )


def allowed_for_company(company_id: int) -> Allowed:
    """Everything of the company's account, starting with that company (tenant.use())."""
    from powererp.models import Company

    with _reader() as r:
        account = r.execute(select(Company.account_id).where(Company.id == company_id)).scalar()
        if account is None:
            raise NoTenant(f"company {company_id} does not exist")
        companies = _companies(r, int(account), None, {})
    if not any(c.id == company_id for c in companies):  # inactive: a job may still work on it
        companies = companies + _companies_inactive(company_id)
    return Allowed(account_id=int(account), companies=companies, default_company_id=company_id)


def _companies_inactive(company_id: int) -> tuple[CompanyInfo, ...]:
    from powererp.models import Branch, Company

    with _reader() as r:
        tz = r.execute(select(Company.timezone).where(Company.id == company_id)).scalar()
        branches = tuple(
            BranchInfo(b.id, b.company_id, bool(b.active), bool(b.is_main), b.timezone)
            for b in r.execute(
                select(Branch.id, Branch.company_id, Branch.active, Branch.is_main, Branch.timezone)
                .where(Branch.company_id == company_id)
                .order_by(Branch.id)
            ).all()
        )
    return (CompanyInfo(id=company_id, branches=branches, timezone=tz),)


# single tenancy: the first company and its main branch, per engine (database.init() opens a new one: two databases
# opened one after the other in a process never share it). Once known it needs no session (scheduler threads).
_single: weakref.WeakKeyDictionary[Engine, Tenant] = weakref.WeakKeyDictionary()


def first_company_id() -> int:
    """The first company (the active ones first): the single-tenant default, and the platform's own company that
    the start-up works on in SaaS mode (powererp.factory)."""
    from powererp.models import Company

    with _reader() as r:
        cid = r.execute(select(Company.id).order_by(Company.active.desc(), Company.id).limit(1)).scalar()
    if cid is None:
        raise NoTenant("no company in the database (migration 0001 creates the first one)")
    return int(cid)


def single_default() -> Tenant:
    """The tenant of a single-tenant deployment when nobody chose one: the first company and its main branch."""
    engine = database.engine
    assert engine is not None, "database.init() first"
    t = _single.get(engine)
    if t is None:
        cid = first_company_id()
        t = choose(allowed_for_company(cid))
        _single[engine] = t
        if known() is t:  # outside a request and a use(): the open transaction works on it from now on
            _apply(t)
    return t


def forget() -> None:
    """Drop the cached single-tenant default (a company's or branch's time zone or main branch changed)."""
    _single.clear()


# ---------------------------------------------------------------- the current tenant

# (tenant, the request it was set in or None): a use() outside a request never leaks into a request run inside it
# (a test client call), and one inside a request is that request's
_used: ContextVar[tuple[Tenant, object | None] | None] = ContextVar("powererp_tenant", default=None)


def _request_marker() -> object | None:
    return request._get_current_object() if has_request_context() else None  # type: ignore[attr-defined]


def _header_id(name: str) -> int | None:
    raw = (request.headers.get(name) or "").strip()
    if not raw:
        return None
    if not raw.isdigit() or len(raw) > 18:
        raise _forbidden()
    return int(raw)


def _allowed_for_request() -> Allowed | None:
    """What the caller of this request may use; None for a request without a caller (API key, open paths)."""
    agent = g.get("_erp_agent")
    if agent:
        return allowed_for_key(int(agent["id"]))
    user = g.get("_erp_user")
    if user:
        return allowed_for_user(int(user["id"]))
    return None


def _caller() -> str:
    if g.get("_erp_agent"):
        return "key"
    if g.get("_erp_user"):
        return "user"
    if session.get("uid"):
        return "unchecked"  # a session the guard has not checked (open paths): never trusted for a tenant
    return "none"


def resolve_request(require_branch: bool = True) -> Tenant | None:
    """The tenant of this request from its caller and the X-Company / X-Branch headers (see the top); kept for the
    rest of the request. The guard calls it once after authentication.

    AppError 403 context_forbidden for a header outside what the caller may use (always), 403 no_branch when nothing
    is left (require_branch=False: None instead, for the account routes that answer without a branch).
    NoTenant for a request without a caller in SaaS mode."""
    if (t := g.get("_erp_tenant")) is not None:
        return t
    want_company, want_branch = _header_id(COMPANY_HEADER), _header_id(BRANCH_HEADER)
    caller = _caller()
    if caller in ("key", "user"):
        allowed = _allowed_for_request()
        if allowed is None:  # the user or key went away during the request: nothing it may use
            raise _forbidden()
        try:
            t = choose(allowed, want_company, want_branch)
        except AppError as err:
            if err.code == "no_branch" and not require_branch:
                return None
            raise
    elif config.is_saas():
        raise NoTenant("a request without a caller has no tenant in SaaS mode")
    else:
        t = single_default()  # ERP_API_KEY and the open paths of a single-tenant deployment: the headers are ignored
    g._erp_tenant = t
    _apply(t)
    return t


def allowed() -> Allowed | None:
    """What the caller of this request may use (the switcher of `me`), None without a caller."""
    return _allowed_for_request() if has_request_context() else None


def switch(company_id: int, branch_id: int | None = None) -> Tenant:
    """The caller of this request works in this company / branch from now on in the request (POST
    /api/auth/context). 403 context_forbidden outside what it may use; 409 inactive/branchId for an inactive branch."""
    found = _allowed_for_request()
    if found is None:
        raise _forbidden()
    if branch_id is not None:
        for c in found.companies:
            for b in c.branches:
                if b.id == branch_id and c.id == company_id and not b.active:
                    raise AppError("inactive", "branchId", status=409)
    t = choose(replace(found, default_branch_id=None), company_id, branch_id)
    g._erp_tenant = t
    _apply(t)
    return t


def current() -> Tenant:
    """The tenant of the work being done (see the top). NoTenant when there is none; AppError 403 from the request's
    resolution."""
    used = _used.get()
    if used is not None and used[1] is _request_marker():
        return used[0]
    if has_request_context():
        t = resolve_request()
        assert t is not None
        return t
    if not config.is_saas():
        return single_default()
    raise NoTenant("no tenant: use tenant.use(company_id) outside a request")


def peek() -> Tenant | None:
    """The tenant when one is set or the request can resolve one, else None (never raises): the business clock
    (values.today()) falls back to ERP_TIMEZONE outside a tenant."""
    used = _used.get()
    if used is not None and used[1] is _request_marker():
        return used[0]
    if not has_request_context():
        return None
    if (t := g.get("_erp_tenant")) is not None:
        return t
    try:
        return resolve_request()
    except (AppError, NoTenant, RuntimeError):
        return None


@contextmanager
def use(company: int | Tenant, branch_id: int | None = None) -> Iterator[Tenant]:
    """Work on this company (its main branch, or `branch_id`) inside the block: jobs, sign-up, seed, tests.
        with tenant.use(company_id):
            store("products").all()
    A Tenant is used as is. NoTenant when the company does not exist; 403 context_forbidden for a branch of another
    company."""
    t = company if isinstance(company, Tenant) else choose(allowed_for_company(company), company, branch_id)
    token = _used.set((t, _request_marker()))
    try:
        _apply(t)  # e.g. the sign-up's verify, after the company insert, in the same transaction
        yield t
    except BaseException:
        _used.reset(token)
        with suppress(Exception):  # the transaction may be failed already: the error of the block is the one to see
            _apply(known())
        raise
    _used.reset(token)
    _apply(known())  # the enclosing tenant again (none: no row under RLS) for the rest of the transaction


# ---------------------------------------------------------------- the database context (row-level security)


def known() -> Tenant | None:
    """The tenant already chosen for the work being done, without resolving one and without a query (it runs in the
    begin of every transaction): the use() of this request / context, else the request's resolved tenant, else
    (single tenancy, outside a request) the cached first company. None: nothing set, no row under RLS."""
    used = _used.get()
    if used is not None and used[1] is _request_marker():
        return used[0]
    if has_request_context():
        return g.get("_erp_tenant")
    if config.tenancy() != config.TENANCY_SAAS and database.engine is not None:
        return _single.get(database.engine)
    return None


def _ids(t: Tenant | None) -> tuple[int, int] | None:
    return None if t is None else (t.company_id, t.account_id)


def _known_ids() -> tuple[int, int] | None:
    try:
        return _ids(known())
    except Exception:  # never break the begin of a transaction: no context = no row (fail closed)
        return None


def _apply(t: Tenant | None) -> None:
    database.apply_context(_ids(t))


database.set_context_provider(_known_ids)


def account_id() -> int:
    return current().account_id


def company_id() -> int:
    """The company of the work being done: the only way a repository gets it (docs/decisions/0038 §2)."""
    return current().company_id


def branch_id() -> int | None:
    return current().branch_id


def branch_ids() -> tuple[int, ...] | None:
    """The branches the caller may use in its company; None = every one."""
    return current().branch_ids


def timezone() -> str | None:
    t = peek()
    return t.timezone if t is not None else None


def scope(table: FromClause) -> list[ColumnElement[bool]]:
    """[table.c.company_id == the tenant's company]: add it to every read, update and delete of a company table."""
    return [table.c.company_id == company_id()]


def branch_scope(table: FromClause, shared: bool = False) -> list[ColumnElement[bool]]:
    """[table.c.branch_id IN (the caller's branches)], or [] when the caller may use every branch of its company.
    shared: a row with no branch is the whole company's and is kept too (leads, records: 0039 §1)."""
    ids = branch_ids()
    if ids is None:
        return []
    if shared:
        return [or_(table.c.branch_id.is_(None), table.c.branch_id.in_(ids))]
    return [table.c.branch_id.in_(ids)]


def tenancy() -> str:
    return config.tenancy()


__all__: Sequence[str] = (
    "Allowed",
    "BranchInfo",
    "CompanyInfo",
    "NoTenant",
    "Tenant",
    "account_id",
    "allowed",
    "branch_id",
    "first_company_id",
    "branch_ids",
    "branch_scope",
    "choose",
    "company_id",
    "current",
    "forget",
    "known",
    "peek",
    "resolve_request",
    "scope",
    "single_default",
    "switch",
    "use",
)
