"""Unit tests of customers v2 (docs/decisions/0041 section 2.2) and of the record scope helper (0039 section 5)."""

import pytest
from sqlalchemy import Column, MetaData, Table, Text
from sqlalchemy.dialects import postgresql

from powererp.core.errors import AppError
from powererp.core.record_scope import EVERYTHING, RecordScope, scope_of
from powererp.modules.common.memory import MemoryRepository
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.sales.customers import CustomerService, normalize_email, normalize_name
from tests.unit.helpers import memory


class Numbering:
    """The numbering of doc_sequences: next() takes, peek() looks."""

    def __init__(self):
        self.value = 1

    def next(self, kind):
        self.value += 1
        return self.value - 1

    def peek(self, kind):
        return self.value


class Repo(MemoryRepository):
    """The memory repository with the duplicates query of CustomerStore (e-mail only, enough for the service)."""

    def duplicates(self, email_norm, name_norm, exclude="", scope=None, limit=20):
        self.asked = (email_norm, name_norm, exclude, scope is not None)
        return [{"cCode": r["cCode"]} for r in self.rows if email_norm and r.get("cEmailNorm") == email_norm]


def make(scope=EVERYTHING, numbering=None, in_use=lambda code: False, rows=()):
    refs = {
        "tax_groups": memory([{"cCode": "QC"}]).get,
        "warehouses": memory([]).get,
        "record_scope": lambda: scope,
        "company_currency": lambda: "cad",
        "currency_in_use": in_use,
    }
    if numbering is not None:
        refs["numbering"] = numbering
    return CustomerService(Repo(list(rows)), refs, ReferenceRegistry())


BASE = {"cName": "C", "cTaxGroup": "QC"}


def test_normalize():
    assert normalize_name("  Boulangerie   Ste-Thérèse Ltée. ") == "boulangerie ste therese"
    assert normalize_name("Maple Foods Distribution Ltd.") == "maple foods distribution"
    assert normalize_name("ACME, Inc") == "acme" and normalize_name("Les Fromages LLC") == "les fromages"
    assert normalize_name("Incroyable Inc") == "incroyable"  # a word that starts like a suffix stays
    assert normalize_email(" AP@Example.COM ") == "ap@example.com"


def test_defaults_status_and_currency():
    svc = make()
    c = svc.create({**BASE, "cCode": "a", "cEmail": "X@Y.example"})
    assert (c["cStatus"], c["lActive"], c["cCurrency"], c["iVersion"]) == ("active", True, "CAD", 0)
    assert (c["cEmailNorm"], c["cNameNorm"]) == ("x@y.example", "c")
    c = svc.update(["A"], {"lActive": False})
    assert (c["cStatus"], c["lActive"], c["iVersion"]) == ("archived", False, 1)
    c = svc.update(["A"], {"cStatus": "on_hold"})
    assert (c["cStatus"], c["lActive"]) == ("on_hold", True)
    with pytest.raises(AppError) as e:
        svc.create({**BASE, "cCode": "b", "cCurrency": "CA"})
    assert (e.value.code, e.value.field) == ("invalid_value", "cCurrency")


def test_currency_in_use_and_stale_version():
    svc = make(in_use=lambda code: code == "A")
    svc.create({**BASE, "cCode": "a"})
    svc.create({**BASE, "cCode": "b"})
    with pytest.raises(AppError) as e:
        svc.update(["A"], {"cCurrency": "USD"})
    assert (e.value.code, e.value.status, e.value.detail) == ("currency_in_use", 409, "CAD")
    assert svc.update(["B"], {"cCurrency": "USD"})["cCurrency"] == "USD"
    assert svc.update(["A"], {"cNotes": "x", "iVersion": 0})["iVersion"] == 1
    with pytest.raises(AppError) as e:
        svc.update(["A"], {"cNotes": "y", "iVersion": 0})
    assert (e.value.code, e.value.status, e.value.detail) == ("stale_version", 409, "1")


def test_external_id_unique_and_credit_hold():
    svc = make()
    svc.create({**BASE, "cCode": "a", "cExternalId": "EXT-1"})
    with pytest.raises(AppError) as e:
        svc.create({**BASE, "cCode": "b", "cExternalId": "ext-1"})
    assert (e.value.code, e.value.status, e.value.detail) == ("duplicate", 409, "A")
    with pytest.raises(AppError) as e:
        svc.create({**BASE, "cCode": "c", "lCreditHold": True})
    assert (e.value.code, e.value.field) == ("required", "cCreditHoldReason")


def test_contact_uids_are_kept():
    svc = make()
    c = svc.create({**BASE, "cCode": "a", "contacts": [{"cName": "P", "cEmail": "p@a.example", "lInvoices": True}]})
    uid = c["contacts"][0]["cUid"]
    assert uid and c["contacts"][0]["lBilling"] is True  # the alias
    assert svc.invoice_emails(c) == ["p@a.example"]
    c = svc.update(["A"], {"contacts": [{"cName": "Q"}, {"cName": "P2", "cEmail": "P@a.example"}]})
    assert c["contacts"][1]["cUid"] == uid and c["contacts"][0]["cUid"] not in ("", uid)
    view = svc.view(c)
    assert view["contacts"][1]["lInvoices"] is False  # lBilling not sent: false


def test_record_scope_list_get_update_and_lookup():
    rows = [
        {"cCode": "MINE", "cName": "M", "cSalesperson": "Rita", "cTeam": "", "lActive": True},
        {"cCode": "THEIRS", "cName": "T", "cSalesperson": "bob", "cTeam": "EST", "lActive": True},
        {"cCode": "FREE", "cName": "F", "cSalesperson": "", "cTeam": "", "lActive": True},
    ]
    svc = make(scope=RecordScope("own", "rita"), rows=rows)
    assert [r["cCode"] for r in svc.list()] == ["MINE", "FREE"]
    assert [x["code"] for x in svc.lookup()[0]] == ["MINE", "FREE"]
    assert svc.get("mine")["cCode"] == "MINE"
    for call in (lambda: svc.get("THEIRS"), lambda: svc.update(["THEIRS"], {"cNotes": "x"})):
        with pytest.raises(AppError) as e:
            call()
        assert e.value.status == 404
    assert svc.find("THEIRS") is not None  # the other modules (invoices) still find it
    team = make(scope=scope_of("team", "rita", teams_of=lambda user: ["est"]), rows=rows)
    assert [r["cCode"] for r in team.list()] == ["MINE", "THEIRS", "FREE"]
    svc.duplicates(email="X@y.example")
    assert svc.repo.asked == ("x@y.example", "", "", True)  # the scope goes to the query
    with pytest.raises(AppError):
        svc.duplicates()


def test_an_automatic_code_is_taken_under_the_lock_of_the_contacts_limit():
    """The order of the import (the company, then the sequence): the other order dead locks with it."""
    numbering, steps = Numbering(), []
    svc = make(numbering=numbering)
    take = numbering.next
    numbering.next = lambda kind: steps.append("code") or take(kind)
    svc.refs |= {"contacts_lock": lambda: steps.append("lock"), "contacts_limit": lambda n: steps.append(n)}
    svc.create({**BASE, "contacts": [{"cName": "A"}, {"cName": "B"}, {"cName": ""}]})
    assert steps == ["lock", "code", 2]  # the limit counts the contacts kept, as before


def test_automatic_code():
    numbering = Numbering()
    svc = make(numbering=numbering)
    svc.create({**BASE, "cCode": "C-00002"})  # typed in the series
    assert svc.next_code() == "C-00001"
    assert svc.create(BASE)["cCode"] == "C-00001"
    assert svc.next_code() == "C-00003"  # C-00002 is skipped in the preview too
    assert svc.create({**BASE, "cCode": "c-00003"})["cCode"] == "C-00003"  # the preview: the next number
    assert svc.create({**BASE, "cCode": "own"})["cCode"] == "OWN"
    assert make().next_code() == ""  # no numbering: the code is typed


def test_scope_helper():
    own = RecordScope("own", "Rita")
    assert own.allows("rita") and own.allows("") and not own.allows("bob", "EST")
    assert scope_of("team", "rita", teams_of=lambda u: ["Est"]).allows("bob", "est")
    assert scope_of("own", "rita", admin=True) is EVERYTHING and scope_of("all", "rita") is EVERYTHING
    assert EVERYTHING.where("x") == [] and EVERYTHING.allows("anyone")
    t = Table("x", MetaData(), Column("salesperson", Text), Column("team", Text))
    sql = str(
        own.where_all(t.c.salesperson, t.c.team).compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "lower(coalesce(x.salesperson, ''))" in sql and "'rita'" in sql


def test_the_contacts_are_asked_by_page_in_the_callers_scope():
    """docs/decisions/0046 D3: GET /api/v1/crm/contacts."""
    scope = RecordScope("own", "rep")
    service, asked = make(scope), []
    service.repo.contacts_page = lambda *args: asked.append(args) or (3, [{"cContact": "Ann"}])
    assert service.contacts({}) == {"total": 3, "page": 1, "size": 25, "items": [{"cContact": "Ann"}]}
    assert service.contacts({"q": "a", "customer": "C1", "page": "2", "size": "999", "sort": "-cEmail"})["size"] == 200
    assert asked == [("", "", 1, 25, "cContact", scope), ("a", "C1", 2, 200, "-cEmail", scope)]
    with pytest.raises(AppError) as e:
        service.contacts({"sort": "cMobile"})
    assert (e.value.code, e.value.field) == ("invalid_choice", "sort")
