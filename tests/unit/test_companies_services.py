"""Companies and branches (docs/decisions/0038): the limits of the plans, the main branch rules, the branch prefix of
the document numbers. A memory stand-in of CompanyRepository: no Flask, no database."""

from contextlib import nullcontext

import pytest

from powererp.core.errors import AppError, NotFound
from powererp.modules.companies.service import BranchService, CompanyService, LimitReached, MailSettingsService
from powererp.modules.purchasing.services import DocumentNumbering
from powererp.modules.sales.invoices import CREDIT_PREFIX, number_of


class Repo:
    """CompanyRepository in memory: account 1 with company 10 (main branch 100); account 2 with company 20."""

    def __init__(self):
        self.cos = {
            10: {"id": 10, "account_id": 1, "code": "MAIN", "name": "Nord", "legal_name": "", "bn": "", "gst_number": "",
                 "qst_number": "", "neq": "", "province": "QC", "currency": "CAD", "timezone": None, "active": True, "version": 1},
            20: {"id": 20, "account_id": 2, "code": "MAIN", "name": "Sud", "legal_name": "", "bn": "", "gst_number": "",
                 "qst_number": "", "neq": "", "province": "QC", "currency": "CAD", "timezone": None, "active": True, "version": 1},
        }  # fmt: skip
        self.branches = {100: self._branch(100, 10, "MAIN", True), 200: self._branch(200, 20, "MAIN", True)}
        self.used = set()
        self.locks = 0
        self.mail = {}

    @staticmethod
    def _branch(bid, cid, code, main):
        return {"id": bid, "company_id": cid, "code": code, "name": code, "address1": "", "address2": "", "city": "",
                "province": "", "postal_code": "", "country": "CA", "phone": "", "email": "", "doc_prefix": "",
                "timezone": None, "is_main": main, "active": True, "version": 1}  # fmt: skip

    def lock_account(self, account_id):
        self.locks += 1

    def companies(self, account_id):
        return [c for c in self.cos.values() if c["account_id"] == account_id]

    def company(self, account_id, company_id, lock=False):
        c = self.cos.get(company_id)
        return dict(c) if c and c["account_id"] == account_id else None

    def company_code_taken(self, account_id, code, exclude_id=None):
        return any(c["code"].lower() == code.lower() and c["id"] != exclude_id for c in self.companies(account_id))

    def insert_company(self, account_id, values):
        cid = max(self.cos) + 1
        self.cos[cid] = {"id": cid, "account_id": account_id, "version": 1, **values}
        return cid

    def update_company(self, company_id, values):
        self.cos[company_id].update(values)

    def count_active_companies(self, account_id):
        return sum(1 for c in self.companies(account_id) if c["active"])

    def _account_of(self, b):
        return self.cos[b["company_id"]]["account_id"]

    def branch(self, account_id, branch_id, lock=False):
        b = self.branches.get(branch_id)
        return dict(b) if b and self._account_of(b) == account_id else None

    def branch_code_taken(self, company_id, code, exclude_id=None):
        return any(
            b["company_id"] == company_id and b["code"].lower() == code.lower() and b["id"] != exclude_id
            for b in self.branches.values()
        )

    def insert_branch(self, company_id, values):
        bid = max(self.branches) + 1
        self.branches[bid] = {**self._branch(bid, company_id, values["code"], False), **values}
        return bid

    def update_branch(self, branch_id, values):
        self.branches[branch_id].update(values)

    def clear_main(self, company_id):
        for b in self.branches.values():
            if b["company_id"] == company_id:
                b["is_main"] = False

    def delete_branch(self, branch_id):
        del self.branches[branch_id]

    def count_active_branches(self, account_id):
        return sum(1 for b in self.branches.values() if b["active"] and self._account_of(b) == account_id)

    def branch_in_use(self, company_id, branch_id):
        return branch_id in self.used

    def doc_prefix(self, branch_id):
        return self.branches[branch_id]["doc_prefix"]

    def mail_settings(self, company_id):
        return self.mail.get(company_id)

    def save_mail_settings(self, company_id, values, by, at):
        self.mail[company_id] = {"company_id": company_id, **values, "updated_by": by}


@pytest.fixture
def repo():
    return Repo()


def services(repo, limits=None, account=1):
    limits = limits or {}
    forgot = []
    limit = lambda _a, key: limits.get(key)  # noqa: E731
    companies = CompanyService(repo, lambda: account, limit, lambda: forgot.append(1))
    branches = BranchService(repo, lambda: account, limit, lambda: forgot.append(1), lambda: 10, lambda: 100)
    return companies, branches, forgot


# ------------------------------------------------------------------ limits of the plans


# ------------------------------------------------------------------ companies


def test_a_company_comes_with_its_main_branch_and_counts_against_max_companies(repo):
    companies, _branches, forgot = services(repo, {"max_companies": 2})
    co = companies.create({"code": "HOLD", "name": "Gestion", "bn": "123-456-789"})
    assert co["bn"] == "123456789" and co["province"] == "QC" and co["active"] is True
    [main] = [b for b in repo.branches.values() if b["company_id"] == co["id"]]
    assert (main["code"], main["is_main"]) == ("HOLD", True) and forgot and repo.locks == 1
    with pytest.raises(LimitReached) as err:
        companies.create({"code": "THIRD", "name": "x"})
    assert err.value.to_dict() == {
        "error": "limit_reached",
        "field": "max_companies",
        "detail": {"limit": 2, "used": 2},
    }
    assert companies.create({"code": "OFF", "name": "x", "active": False})["active"] is False  # not counted


def test_another_accounts_company_is_not_found(repo):
    companies, _b, _f = services(repo)
    with pytest.raises(NotFound):
        companies.get(20)
    with pytest.raises(NotFound):
        companies.update(20, {"name": "x"})
    assert [c["id"] for c in companies.list()] == [10]


# ------------------------------------------------------------------ branches


def test_the_main_branch_rules(repo):
    _c, branches, _f = services(repo)
    with pytest.raises(AppError) as err:
        branches.update(100, {"active": False})
    assert (err.value.code, err.value.field, err.value.status) == ("main_branch", "active", 409)
    with pytest.raises(AppError) as err:
        branches.delete(100)
    assert err.value.code == "main_branch"
    b = branches.create({"code": "QC", "name": "Québec", "isMain": True})
    assert b["isMain"] and not repo.branches[100]["is_main"] and b["companyId"] == 10


def test_a_branch_over_the_limit_and_one_in_use(repo):
    _c, branches, _f = services(repo, {"max_branches": 2})
    b = branches.create({"code": "QC", "name": "Québec"})
    with pytest.raises(LimitReached):
        branches.create({"code": "MTL", "name": "Montréal"})
    off = branches.create({"code": "MTL", "name": "Montréal", "active": False})
    with pytest.raises(LimitReached):
        branches.update(off["id"], {"active": True})
    assert branches.update(off["id"], {"city": "Montréal"})["city"] == "Montréal"  # not a reactivation
    repo.used.add(b["id"])
    with pytest.raises(AppError) as err:
        branches.delete(b["id"])
    assert err.value.code == "in_use"
    branches.delete(off["id"])
    assert off["id"] not in repo.branches


def test_a_branch_of_another_account_is_not_found_nor_usable(repo):
    _c, branches, _f = services(repo)
    with pytest.raises(NotFound):
        branches.get(200)
    with pytest.raises(AppError) as err:
        branches.create({"companyId": 20, "code": "X", "name": "x"})
    assert (err.value.code, err.value.field) == ("unknown_ref", "companyId")


def test_the_prefix_of_the_branch_of_the_work_being_done(repo):
    _c, branches, _f = services(repo)
    assert branches.doc_prefix() == ""
    branches.update(100, {"docPrefix": "MTL"})
    assert branches.doc_prefix() == "MTL"
    assert branches.doc_prefix(100) == "MTL"  # the branch a document belongs to, named


# ------------------------------------------------------------------ mail settings


class Cipher:
    def encrypt(self, value):
        return "x" + value

    def decrypt(self, value):
        return value[1:]


def test_the_mail_passwords_are_encrypted_kept_and_cleared(repo, monkeypatch):
    monkeypatch.setenv("ERP_MAIL_ALLOW_PRIVATE", "1")  # a stub server, its name does not resolve (0051)
    mail = MailSettingsService(repo, lambda: 1, lambda _cid: nullcontext(), lambda: Cipher(), lambda s, to: None)
    out = mail.save(10, {"useOwn": True, "smtpHost": "h", "smtpPassword": "pw"}, "marie")
    assert out["hasSmtpPassword"] and repo.mail[10]["smtp_password_enc"] == "xpw"
    assert mail.save(10, {"fromName": "N"}, "marie")["hasSmtpPassword"]
    assert not mail.save(10, {"smtpPassword": ""}, "marie")["hasSmtpPassword"]
    with pytest.raises(AppError) as err:
        mail.save(10, {"useOwn": True, "smtpHost": ""}, "marie")
    assert (err.value.code, err.value.field) == ("required", "smtpHost")
    with pytest.raises(NotFound):
        mail.get(20)


# ------------------------------------------------------------------ document numbers


def test_a_number_is_read_back_whatever_its_branch_prefix():
    assert [DocumentNumbering.number_of(n) for n in ("123", "MTL-123", "mtl-1", "A-B-1", "")] == [
        123,
        123,
        None,
        None,
        None,
    ]
    assert number_of("MTL-NC-4", CREDIT_PREFIX) == 4 and number_of("NC-4", CREDIT_PREFIX) == 4
    assert number_of("MTL-12") == 12 and number_of("MTL-NC") is None
    assert DocumentNumbering(lambda _b: "MTL").prefix() == "MTL-"
    assert DocumentNumbering(lambda _b: "").prefix() == "" and DocumentNumbering().prefix() == ""
    # the branch of the document when given (a sales invoice posted from another branch), else the current one
    prefixes = {None: "QC", 7: "MTL"}
    assert DocumentNumbering(prefixes.get).prefix(7) == "MTL-" and DocumentNumbering(prefixes.get).prefix() == "QC-"


def test_a_company_added_or_reactivated_calls_the_seat_hook_once(repo):
    """Wave 6 (decision 0040 §16): the hook (its Free tier, the seats of the users of every company) runs for an
    active company created and for a reactivation, never for an inactive one nor a plain change."""
    calls = []
    companies = CompanyService(repo, lambda: 1, lambda _a, _k: None, lambda: None, lambda a, c: calls.append((a, c)))
    co = companies.create({"code": "HOLD", "name": "Gestion"})
    assert calls == [(1, co["id"])]
    off = companies.create({"code": "OFF", "name": "x", "active": False})
    assert calls == [(1, co["id"])]
    companies.update(co["id"], {"name": "Gestion Nord"})
    assert len(calls) == 1
    companies.update(off["id"], {"active": True})
    assert calls[-1] == (1, off["id"])


def test_a_refused_seat_check_stops_the_creation(repo):
    def full(_account, _company):
        raise AppError("limit_reached", "seats", status=409)

    companies = CompanyService(repo, lambda: 1, lambda _a, _k: None, lambda: None, full)
    with pytest.raises(AppError) as err:
        companies.create({"code": "HOLD", "name": "Gestion"})
    assert (err.value.code, err.value.field, err.value.status) == ("limit_reached", "seats", 409)
