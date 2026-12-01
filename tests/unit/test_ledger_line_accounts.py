"""Unit tests of the accounting of the document lines (docs/decisions/0026): the pure defaults from the product, the
fill of the empty fields only, the projects service and the AccountingCheck of a project. No database."""

import pytest

from powererp.core.errors import AppError
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.ledger import (
    AccountingCheck,
    CostCenterService,
    GLAccountService,
    LineAccounts,
    ProjectService,
)
from powererp.modules.ledger.line_accounts import fill_empty, product_defaults, split_cost_center
from tests.unit.helpers import memory

STOCKED = {
    "cCode": "P1",
    "lStocked": True,
    "cGLInventory": "1310",
    "cGLPurchase": "5100",
    "cGLSales": "4000",
    "cCostCenter": "200-310",
    "cProject": "PRJ-1",
}


def code_of(fn, *args):
    with pytest.raises(AppError) as e:
        fn(*args)
    return e.value.code, e.value.field, e.value.detail


# ------------------------------------------------------------------ pure functions
def test_cost_center_of_the_product_is_split_in_department_and_sub_department():
    assert split_cost_center("200-310") == ("200", "310")
    assert split_cost_center(" 200 ") == ("200", "")
    assert split_cost_center("") == ("", "")
    assert split_cost_center(None) == ("", "")
    # a department whose code holds a "-": the split that names an existing cost center wins
    known = {("A-1", "X"), ("A-1", "")}
    assert split_cost_center("A-1-X", lambda a, b: (a, b) in known) == ("A-1", "X")
    assert split_cost_center("A-1", lambda a, b: (a, b) in known) == ("A-1", "")
    assert split_cost_center("Z-9", lambda a, b: False) == ("Z", "9")  # unknown: the first "-"


def test_the_gl_of_a_purchase_line_depends_on_the_product_being_stocked():
    assert product_defaults(STOCKED, "purchase") == {"cGL": "1310", "cCC1": "200", "cCC2": "310", "cProject": "PRJ-1"}
    service = {**STOCKED, "lStocked": False}
    assert product_defaults(service, "purchase")["cGL"] == "5100"
    # stocked without an inventory account: no GL (never the purchase account instead)
    assert product_defaults({**STOCKED, "cGLInventory": ""}, "purchase")["cGL"] == ""
    assert product_defaults(STOCKED, "sales") == {"cGL": "4000", "cCC1": "200", "cCC2": "310", "cProject": "PRJ-1"}
    assert product_defaults(None, "sales") == {}


def test_only_the_empty_fields_are_filled_and_the_cost_center_as_a_pair():
    line = {"cGL": "5999", "cCC1": "", "cCC2": "", "cProject": ""}
    filled = fill_empty(line, [None, {"cGL": "1310", "cCC1": "200", "cCC2": "310", "cProject": "PRJ-1"}])
    assert line == {"cGL": "5999", "cCC1": "200", "cCC2": "310", "cProject": "PRJ-1"}
    assert filled == {"cCC1": "200", "cCC2": "310", "cProject": "PRJ-1"}
    # a department typed keeps its own sub-department (empty), never the product's
    line = {"cCC1": "100", "cCC2": ""}
    fill_empty(line, [{"cCC1": "200", "cCC2": "310"}])
    assert (line["cCC1"], line["cCC2"]) == ("100", "")
    # the first source that has a field wins (the PO line before the product)
    line = {"cGL": " "}
    fill_empty(line, [{"cGL": "", "cProject": "FROM-PO"}, {"cGL": "1310", "cProject": "FROM-PRODUCT"}])
    assert (line["cGL"], line["cProject"]) == ("1310", "FROM-PO")
    # nothing to take: the line stays as it is
    line = {"cGL": ""}
    assert fill_empty(line, [{}, None]) == {} and line == {"cGL": ""}


# ------------------------------------------------------------------ services
def _ledger(products=(STOCKED,), accounts=None, projects=None):
    gl = GLAccountService(
        memory(
            accounts
            or [
                {"cCode": "1310", "cDesc": "Stock", "lActive": True},
                {"cCode": "4000", "cDesc": "Ventes", "lActive": True},
                {"cCode": "5100", "cDesc": "Achats", "lActive": True},
                {"cCode": "5900", "cDesc": "Dépenses", "lActive": True, "lRequiresCC": True},
                {"cCode": "9999", "cDesc": "Fermé", "lActive": False},
            ]
        )
    )
    cc = CostCenterService(
        memory(
            [
                {"cCC1": "200", "cCC2": "", "cDesc": "Production", "lActive": True},
                {"cCC1": "200", "cCC2": "310", "cDesc": "Ligne", "lActive": True},
            ],
            keys=("cCC1", "cCC2"),
        )
    )
    pr = ProjectService(memory(projects or [{"cCode": "PRJ-1", "cDesc": "Projet 1", "lActive": True}]))
    rows = {p["cCode"].upper(): p for p in products}
    return gl, cc, pr, LineAccounts(gl, cc, pr, lambda code: rows.get(code.upper()))


def test_line_accounts_fill_from_the_sources_then_the_product():
    _gl, _cc, _pr, accounts = _ledger()
    lines = [
        {"cProductcode": "p1", "cGL": "", "cCC1": "", "cCC2": "", "cProject": ""},
        {"cProductcode": "P1", "cGL": "5100", "cCC1": "200", "cCC2": "", "cProject": ""},  # typed: kept
        {"cProductcode": "NOPE", "cGL": ""},  # unknown product: nothing
        {"cProductcode": "", "cGL": ""},  # no product: nothing
    ]
    accounts.fill(lines, "cProductcode", "purchase")
    assert lines[0] == {"cProductcode": "p1", "cGL": "1310", "cCC1": "200", "cCC2": "310", "cProject": "PRJ-1"}
    assert lines[1] == {"cProductcode": "P1", "cGL": "5100", "cCC1": "200", "cCC2": "", "cProject": "PRJ-1"}
    assert lines[2] == {"cProductcode": "NOPE", "cGL": ""} and lines[3] == {"cProductcode": "", "cGL": ""}
    # the PO line of a reception line comes first
    rec = [{"CodeArticle": "P1"}]
    accounts.fill(rec, "CodeArticle", "purchase", lambda ln: [{"cGL": "5100", "cCC1": "", "cProject": "PRJ-1"}])
    assert (rec[0]["cGL"], rec[0]["cCC1"], rec[0]["cCC2"]) == ("5100", "200", "310")
    sales = [{"cProduct": "P1"}]
    accounts.fill(sales, "cProduct", "sales")
    assert sales[0]["cGL"] == "4000"
    assert accounts.defaults("P1", "sales")["cGL"] == "4000"
    assert code_of(accounts.defaults, "P1", "other")[:2] == ("invalid_choice", "use")


def test_line_accounts_never_fill_what_the_check_would_refuse():
    product = {**STOCKED, "cGLInventory": "9999", "cCostCenter": "777", "cProject": "GONE"}
    _gl, _cc, _pr, accounts = _ledger(products=[product])
    line = {"cProductcode": "P1"}
    accounts.fill([line], "cProductcode", "purchase")
    # an inactive account, an unknown cost center, an unknown project: left empty
    assert (line.get("cGL", ""), line.get("cCC1", ""), line.get("cProject", "")) == ("", "", "")
    # an account that requires a cost center is not filled on a line that has none
    _gl, _cc, _pr, accounts = _ledger(
        products=[{**STOCKED, "lStocked": False, "cGLPurchase": "5900", "cCostCenter": ""}]
    )
    line = {"cProductcode": "P1"}
    accounts.fill([line], "cProductcode", "purchase")
    assert line.get("cGL", "") == ""
    line = {"cProductcode": "P1", "cCC1": "200"}  # with a cost center typed, it is
    accounts.fill([line], "cProductcode", "purchase")
    assert line["cGL"] == "5900"


def test_projects_service_and_the_check_of_a_project():
    refs = ReferenceRegistry()
    used = {"PRJ-1"}
    refs.register("project", lambda code: code in used)
    gl, cc, _pr, _a = _ledger()
    projects = ProjectService(memory([{"cCode": "PRJ-1", "cDesc": "Projet 1", "lActive": True}]), refs)
    row = projects.create({"cCode": " PRJ-2 ", "cDesc": "Projet 2", "cDescEN": "Project 2"})
    assert (row["cCode"], row["lActive"]) == ("PRJ-2", True)
    assert code_of(projects.create, {"cCode": "prj-2", "cDesc": "x"})[:2] == ("duplicate", "cCode")
    assert code_of(projects.create, {"cCode": "PRJ-3"})[:2] == ("required", "cDesc")
    assert projects.update("PRJ-2", {"cDesc": "Deux", "cCode": "OTHER", "lActive": False})["cCode"] == "PRJ-2"
    assert projects.lookup({"lang": "en"}) == ([{"code": "PRJ-1", "label": "Projet 1"}], 20)  # inactive left out
    with pytest.raises(AppError) as e:
        projects.delete("PRJ-1")
    assert (e.value.code, e.value.status) == ("in_use", 409)
    projects.delete("PRJ-2")
    assert projects.find("prj-2") is None
    check = AccountingCheck(gl, cc, projects)
    check.lines([{"cProject": "prj-1"}, {"cGL": "", "cProject": ""}])
    assert code_of(check.lines, [{"cProject": "NOPE"}]) == ("unknown_project", "lines", "1: NOPE")
    projects.update("PRJ-1", {"cDesc": "Projet 1", "lActive": False})
    assert code_of(check.lines, [{}, {"cProject": "PRJ-1"}]) == ("unknown_project", "lines", "2: PRJ-1")


def test_a_fill_reads_each_code_once():
    gl, cc, pr, _a = _ledger()
    calls: dict[str, int] = {}

    def counted(name, fn):
        def wrapper(*args):
            calls[name] = calls.get(name, 0) + 1
            return fn(*args)

        return wrapper

    gl.find, cc.find, pr.find = counted("gl", gl.find), counted("cc", cc.find), counted("pr", pr.find)
    product = counted("product", lambda code: STOCKED if code.upper() == "P1" else None)
    accounts = LineAccounts(gl, cc, pr, product)
    lines = [{"cProductcode": "P1"} for _ in range(30)] + [{"cProductcode": "p1", "cGL": "5100"}]
    accounts.fill(lines, "cProductcode", "purchase", lambda ln: [{"cGL": "1310", "cCC1": "200", "cCC2": "310"}])
    assert calls["product"] == 1
    assert calls["gl"] <= 2 and calls["pr"] == 1 and calls["cc"] <= 3  # per distinct code, never per line
    # the products the caller already read are not read again
    calls.clear()
    accounts.fill([{"cProduct": "P1"}], "cProduct", "sales", products={"P1": STOCKED})
    assert "product" not in calls
