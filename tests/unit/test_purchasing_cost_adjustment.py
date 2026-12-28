"""Unit tests of the cost adjustment of a posted supplier invoice (decision 0025): the pure functions of
purchasing/cost_adjustment.py, Costing.revalue, StockService.revalue and the service on memory repositories (no Flask,
no database: the purchasing repository is replaced by a fake)."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from powererp.core.errors import AppError
from powererp.modules.common.memory import MemoryRepository
from powererp.modules.inventory import build_services
from powererp.modules.inventory.costing import Costing
from powererp.modules.purchasing import cost_adjustment as ca

D = Decimal


# ------------------------------------------------------------------ pure functions


@pytest.mark.parametrize(
    ("inv", "rec", "rate", "expected"),
    [
        ("CAD", "USD", D("1.25"), None),  # the company currency for goods in USD: not a price to compare (0047)
        ("", "USD", D("1.25"), None),  # no currency: the company's
        ("CAD", "CAD", None, D(1)),  # both in the company currency: as it is
        ("usd", "USD", D("1.25"), D("1.25")),  # the reception's: its rate
        ("USD", "USD", None, None),  # the reception's without a rate
        ("EUR", "USD", D("1.25"), None),  # a third currency
    ],
)
def test_invoice_rate(inv, rec, rate, expected):
    assert ca.invoice_rate(inv, rec, "CAD", rate) == expected


def test_booked_costs_map_the_movements_to_the_lines_in_order():
    lines = [
        {"CodeArticle": "p1", "QuantiteRecue": "4"},
        {"CodeArticle": "", "QuantiteRecue": "1"},  # freight: no movement
        {"CodeArticle": "P1", "QuantiteRecue": "6"},
        {"CodeArticle": "SVC", "QuantiteRecue": "1"},  # not stocked: no movement
        {"CodeArticle": "P2", "QuantiteRecue": "0"},  # nothing received
    ]
    moves = [
        {"iNo": 12, "cType": "IN", "cProduct": "P1", "dQty": "6", "dUnitCost": "10.20", "dValue": "61.20"},
        {"iNo": 11, "cType": "IN", "cProduct": "P1", "dQty": "4", "dUnitCost": "10.00", "dValue": "40.00"},
    ]
    assert ca.booked_costs(lines, moves) == {1: ("P1", D(4), D("10.00")), 3: ("P1", D(6), D("10.20"))}


def test_booked_costs_fall_back_on_the_weighted_cost():
    lines = [{"CodeArticle": "P1", "QuantiteRecue": "4"}, {"CodeArticle": "P1", "QuantiteRecue": "6"}]
    moves = [{"iNo": 1, "cType": "IN", "cProduct": "P1", "dQty": "10", "dUnitCost": "9", "dValue": "101.20"}]
    assert ca.booked_costs(lines, moves) == {1: ("P1", D(4), D("10.12")), 2: ("P1", D(6), D("10.12"))}


def test_spread_takes_the_lines_in_order_up_to_what_is_left():
    lines = [(1, D(4), D(10)), (3, D(6), D("10.2"))]
    assert ca.spread(D(5), lines, {}) == ([(1, D(4), D(10)), (3, D(1), D("10.2"))], D(0))
    assert ca.spread(D(5), lines, {1: D(4), 3: D(2)}) == ([(3, D(4), D("10.2"))], D(1))
    assert ca.spread(D(2), lines, {1: D(3)}) == ([(1, D(1), D(10)), (3, D(1), D("10.2"))], D(0))


@pytest.mark.parametrize(
    ("on_hand", "absorbed", "method", "expected"),
    [
        (D(10), D(0), "avg", (D("5.00"), D(10), D("5.00"), D("0.00"), "10.50")),  # all on hand
        (D(4), D(0), "avg", (D("5.00"), D(4), D("2.00"), D("3.00"), "10.50")),  # part on hand
        (D(0), D(0), "avg", (D("5.00"), D(0), D(0), D("5.00"), "10.00")),  # nothing on hand: average unchanged
        (D(-2), D(0), "avg", (D("5.00"), D(0), D(0), D("5.00"), "10.00")),
        (D(12), D(8), "avg", (D("5.00"), D(4), D("2.00"), D("3.00"), "10.1667")),  # the invoice absorbed 8 already
        (D(10), D(0), "std", (D("5.00"), D(10), D(0), D("5.00"), "10.50")),  # std: all variance, average moved
    ],
)
def test_split_piece(on_hand, absorbed, method, expected):
    s = ca.split_piece(D("0.5"), D(10), on_hand, absorbed, method, "10.00")
    assert (s["total"], s["stock_qty"], s["stock_amount"], s["amount"], s["avg_after"]) == expected
    assert s["amount"] + s["stock_amount"] == s["total"]


def test_split_piece_never_takes_the_average_below_zero():
    s = ca.split_piece(D(-5), D(10), D(2), D(0), "avg", "1.00")  # 2 on hand worth 2.00, a drop of 50.00
    assert (s["stock_amount"], s["amount"], s["avg_after"]) == (D("-2.00"), D("-48.00"), "0.00")


def test_the_price_billed_keeps_the_precision_of_its_amount():
    assert ca.line_price({"dQuantite": "100", "dCoutUnitaire": "12.35", "dMontant": "1234.56"}) == D("12.3456")
    assert ca.line_price({"dQuantite": "3", "dCoutUnitaire": "3.33", "dMontant": "10.00"}) == D("3.3333")
    assert ca.line_price({"dQuantite": "", "dCoutUnitaire": "7.50", "dMontant": "7.50"}) == D("7.50")  # qty empty: 1
    assert ca.line_price({"dQuantite": "2", "dCoutUnitaire": "4.10", "dMontant": ""}) == D("4.10")  # no amount
    assert ca.line_price({"dQuantite": "2", "dCoutUnitaire": "0", "dMontant": "0"}) == D(0)


@pytest.mark.parametrize(
    ("conv", "booked", "qty", "same"),
    [
        (D("12.35"), D("12.3456"), D(1), True),  # one unit billed at the rounded price
        (D("12.35"), D("12.3456"), D(100), False),  # 1235.00 vs 1234.56
        (D("12.3456"), D("12.3456"), D(100), True),
        (D("10.004"), D("10.00"), D(1), True),
        (D("10.01"), D("10.00"), D(1), False),
    ],
)
def test_same_amount_to_the_cent(conv, booked, qty, same):
    assert ca.same_amount(conv, booked, qty) is same


def test_the_value_booked_is_the_one_of_the_movement():
    lines = [{"CodeArticle": "P1", "QuantiteRecue": "1000000"}]
    move = {"iNo": 1, "cType": "IN", "cProduct": "P1", "dQty": "1000000", "dUnitCost": "0.0016", "dValue": "1646.28"}
    assert ca.booked_values(lines, [move]) == {1: D("1646.28")}
    assert ca.booked_costs(lines, [move]) == {1: ("P1", D(1000000), D("0.00164628"))}  # 0.0016 does not give it
    ten = [{"CodeArticle": "P1", "QuantiteRecue": "10"}]
    move = {**move, "dQty": "10", "dUnitCost": "10.00", "dValue": "100.01"}  # a cent of the average before it
    assert ca.booked_costs(ten, [move]) == {1: ("P1", D(10), D("10.00"))}


@pytest.mark.parametrize(
    ("price", "qty", "taken", "value", "expected"),
    [
        ("0.0012", 1_000_000, 0, "1646.28", "0"),  # the price of the reception
        ("0.0012", 1_000, 5_000, "1646.29", "0"),  # the cent a movement may be off is no difference
        ("0.0013", 1_000_000, 0, "1646.28", "137.19"),
        ("0.0013", 500_000, 0, "1646.29", "68.59"),  # 891.74 - 823.15 (half of 1,646.29, half up), then the rest
        ("0.0013", 500_000, 500_000, "1646.29", "68.60"),
        ("0.0012", 1_000_000, 0, "1600.00", "46.28"),  # booked at 0.0016: what the rounding took
    ],
)
def test_piece_difference(price, qty, taken, value, expected):
    got = ca.piece_difference(D(price), D("1.3719"), D(qty), D(taken), D(1_000_000), D(value), D("0.0012"))
    assert got == D(expected)


def test_a_standard_cost_needs_its_standard_cost():
    assert ca.cost_method({"cCostMethod": "std", "dStdCost": "9.00"}) == "std"
    assert ca.cost_method({"cCostMethod": "std", "dStdCost": ""}) == "avg"
    assert ca.cost_method({"cCostMethod": "std"}) == "avg"
    assert ca.cost_method({"cCostMethod": "avg", "dStdCost": "9"}) == "avg"
    assert ca.cost_method({}) == "avg"


@pytest.mark.parametrize("bad", ["2026-13-01", "2026-11-01x", "2026-11-1", "2026-11-01T10:00", "tomorrow"])
def test_a_report_date_is_exactly_a_day(bad):
    with pytest.raises(AppError) as e:
        ca.CostAdjustmentService.report(date_to=bad)
    assert (e.value.code, e.value.field) == ("invalid_date", "to")


def test_the_migration_downgrade_stops_while_there_is_accounting_data(monkeypatch):
    """0041's downgrade changes nothing while VAL movements or price differences exist (the first query that finds
    rows stops it, before any change)."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0041_purchase_price_variance.py"
    spec = importlib.util.spec_from_file_location("m0041", path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    done: list[str] = []

    class Bind:
        def __init__(self, hits):
            self.hits = hits

        def execute(self, sql):
            q = str(sql)
            done.append(q)
            return SimpleNamespace(all=lambda: [(1, 7, "P1", "7")] if any(h in q for h in self.hits) else [])

    def fake_op(hits):
        return SimpleNamespace(
            get_bind=lambda: Bind(hits),
            execute=lambda *a: done.append("CHANGE"),
            drop_index=lambda *a, **k: done.append("CHANGE"),
            drop_table=lambda *a, **k: done.append("CHANGE"),
            drop_constraint=lambda *a, **k: done.append("CHANGE"),
        )

    for hits, what in ((["stock_movements"], "type VAL"), (["purchase_price_variances"], "purchase price variances")):
        done.clear()
        monkeypatch.setattr(mig, "op", fake_op(hits))
        with pytest.raises(RuntimeError, match=what):
            mig.downgrade()
        assert "CHANGE" not in done
    done.clear()
    monkeypatch.setattr(mig, "op", fake_op([]))
    mig.downgrade()  # nothing recorded: it goes back
    assert "CHANGE" in done


def test_costing_revalue():
    assert Costing.revalue("10.00", D(4), D("2.00")) == "10.50"
    assert Costing.revalue("10.12", D(10), D("0.30")) == "10.15"
    assert Costing.revalue("3", D(3), D("1")) == "3.3333"
    assert Costing.revalue("", D(0), D(5)) == ""  # nothing on hand: unchanged, as it was
    assert Costing.revalue("1.00", D(1), D(-5)) == "0.00"


def test_warnings_of_a_posted_invoice():
    inv = {
        "cNoCommAch": "PO1",
        "cDevise": "CAD",
        "lines": [
            {"cCodeProduit": "P1", "dQuantite": "5", "iNoReception": ""},  # 1: no reception number
            {"cCodeProduit": "LINE", "dQuantite": "1", "iNoReception": ""},  # 2: no product: nothing to say
            {"cCodeProduit": "P1", "dQuantite": "5", "iNoReception": "R9"},  # 3: unknown
            {"cCodeProduit": "P1", "dQuantite": "5", "iNoReception": "R2"},  # 4: not in the stock yet
            {"cCodeProduit": "SVC", "dQuantite": "5", "iNoReception": "R1"},  # 5: not stocked: nothing
            {"cCodeProduit": "P1", "dQuantite": "5", "iNoReception": "R1"},  # 6: 3 adjusted of 5
            {"cCodeProduit": "P1", "dQuantite": "2", "iNoReception": "R1"},  # 7: in full
            {"cCodeProduit": "P2", "dQuantite": "2", "iNoReception": "R1"},  # 8: R1 received no P2
        ],
    }
    rows = [{"invoice_line": 6, "qty": D(3)}, {"invoice_line": 7, "qty": D(1)}, {"invoice_line": 7, "qty": D(1)}]
    r1_lines = [{"CodeArticle": "p1", "QuantiteRecue": "10"}, {"CodeArticle": "P2", "QuantiteRecue": "0"}]
    recs = {"R9": None, "R2": {"lStockPosted": False}, "R1": {"lStockPosted": True, "Devise": "CAD", "lines": r1_lines}}
    stocked = {"P1": True, "SVC": False, "P2": True}
    got = ca.warnings_of(inv, rows, recs, stocked, "CAD", lambda r: (D(1), "CAD"))
    assert [(w["iLine"], w["code"], w["detail"]) for w in got] == [
        (1, "no_reception", ""),
        (3, "unknown_reception", ""),
        (4, "not_in_stock", ""),
        (6, "qty_over_received", "3"),
        (8, "not_on_reception", ""),
    ]
    other = {**inv, "cDevise": "EUR", "lines": inv["lines"][6:7]}
    got = ca.warnings_of(other, [], recs, {"P1": True}, "CAD", lambda r: (D("1.3"), "USD"))
    assert [(w["code"], w["detail"]) for w in got] == [("currency_mismatch", "EUR / USD")]


def test_report_csv_writes_formulas_as_text():
    report = {"items": [{"cNoFacture": "=HYPERLINK(1)", "cNoFourn": "S1", "dAmount": "-3.00"}]}
    text = ca.report_csv(report, "en")
    head, line = text.splitlines()
    assert head.startswith("Invoice date,Invoice (ERP),Invoice number,Supplier")
    assert ",'=HYPERLINK(1),S1," in line and ",-3.00," in line  # a negative amount stays a number


# ------------------------------------------------------------------ the stock service


@pytest.fixture
def stock():
    from powererp.modules.inventory.ledger import MemoryLedger

    repos = {
        "warehouses": MemoryRepository([{"cCode": "W1", "lUseLocations": False, "lAllowNegative": False}]),
        "locations": MemoryRepository([], keys=("cWarehouse", "cCode")),
        "products": MemoryRepository(
            [
                {"cCode": "P1", "lStocked": True, "cCostMethod": "avg", "dAvgCost": "", "dLastCost": "", "lines": []},
                {
                    "cCode": "S1",
                    "lStocked": True,
                    "cCostMethod": "std",
                    "dStdCost": "9.00",
                    "dAvgCost": "",
                    "lines": [],
                },
            ]
        ),
        "stock_params": MemoryRepository([], keys=("cProduct", "cWarehouse")),
    }
    return build_services(repos, MemoryLedger(), {}, username=lambda: "tester")["stock"]


def test_revalue_writes_the_costs_and_a_val_movement_without_quantity(stock):
    stock.add({"cType": "IN", "cProduct": "P1", "dQty": "10", "dUnitCost": "10", "cWarehouse": "W1"})
    m = stock.revalue("P1", D("5.00"), "10.50", "10.50", "7", "W1", "SUP", "F-1 · REC 1-1", "2026-11-20", "ann")
    assert (m["cType"], m["dQty"], m["dValue"], m["dUnitCost"], m["dAvgCostAfter"]) == (
        "VAL",
        "0",
        "5.00",
        "10.50",
        "10.50",
    )
    assert (m["cDocType"], m["cDocNo"], m["dDate"], m["cUser"], m["cLocation"]) == ("INV", "7", "2026-11-20", "ann", "")
    p = stock.products_repo.get("P1")
    assert (p["dAvgCost"], p["dLastCost"]) == ("10.50", "10.50")
    assert stock.product_totals("P1") == (10.0, 0.0)  # no quantity: the balances do not move


def test_revalue_without_a_change_writes_the_last_cost_only(stock):
    stock.add({"cType": "IN", "cProduct": "P1", "dQty": "10", "dUnitCost": "10", "cWarehouse": "W1"})
    count = len(stock.ledger.all())
    assert stock.revalue("P1", D(0), "10.00", "10.00", "7", "W1") is None
    assert stock.revalue("NOPE", D(1), "1", "1", "7", "W1") is None
    assert len(stock.ledger.all()) == count
    assert stock.products_repo.get("P1")["dLastCost"] == "10.00"


def test_a_manual_value_adjustment_is_refused(stock):
    with pytest.raises(AppError) as e:
        stock.add_manual({"cType": "VAL", "cProduct": "P1", "dQty": "1", "cWarehouse": "W1"})
    assert (e.value.code, e.value.field) == ("invalid_choice", "cType")


# ------------------------------------------------------------------ the service (memory)


class FakeRepo:
    """The purchasing repository functions the service uses, in memory."""

    def __init__(self, invoices=()):
        self.rows: list[dict] = []
        self.invoices = list(invoices)

    def ppv_of_invoice(self, no):
        return [r for r in self.rows if r["invoice_no"] == int(no)]

    def ppv_adjusted(self, numbers):
        out: dict = {}
        for r in self.rows:
            if r["reception_no"] in set(numbers):
                key = (r["reception_no"], r["reception_line"])
                out[key] = out.get(key, D(0)) + r["qty"]
        return out

    def ppv_insert(self, no, rows):
        self.rows.extend(rows)

    def posted_invoices_naming(self, no, statuses):
        return [
            i
            for i in self.invoices
            if i["cStatut"] in statuses and any(ln.get("iNoReception") == no for ln in i["lines"])
        ]


def _service(stock, monkeypatch, rec, invoices=()):
    fake = FakeRepo(invoices)
    monkeypatch.setattr(ca, "repo", fake)
    reception_stock = SimpleNamespace(
        receptions=SimpleNamespace(find=lambda no: rec if no == rec["NoReception"] else None),
        movements=lambda no: [m for m in stock.ledger.all() if m["cDocType"] == "REC" and m["cDocNo"] == no],
        rate=lambda r: (D(1), "CAD"),
    )
    return ca.CostAdjustmentService(lambda: stock, reception_stock, lambda: "ann", lambda: "CAD"), fake


def _receive(stock, no, code, qty, cost):
    stock.add(
        {
            "cType": "IN",
            "cProduct": code,
            "dQty": qty,
            "dUnitCost": cost,
            "cWarehouse": "W1",
            "cDocType": "REC",
            "cDocNo": no,
        }
    )


REC = {
    "NoReception": "R1",  # (its lines below)
    "Entrepot": "W1",
    "lStockPosted": True,
    "Devise": "CAD",
    "lines": [{"CodeArticle": "P1", "QuantiteRecue": "10"}, {"CodeArticle": "S1", "QuantiteRecue": "10"}],
}


def _inv(lines, status="Posted", no=7):
    return {
        "id": no,
        "cNoFourn": "SUP",
        "cNoFacture": "F-1",
        "dDateFacture": "2026-11-20",
        "cDevise": "CAD",
        "cStatut": status,
        "lines": lines,
    }


def test_the_service_adjusts_each_line_once(stock, monkeypatch):
    _receive(stock, "R1", "P1", "10", "10")
    _receive(stock, "R1", "S1", "10", "10")
    svc, fake = _service(stock, monkeypatch, REC)
    inv = _inv(
        [
            {"cCodeProduit": "P1", "dQuantite": "4", "dCoutUnitaire": "10.50", "iNoReception": "R1", "cGL": "5000"},
            {"cCodeProduit": "S1", "dQuantite": "10", "dCoutUnitaire": "11", "iNoReception": "R1"},
            {"cCodeProduit": "P1", "dQuantite": "8", "dCoutUnitaire": "10.50", "iNoReception": "R1"},  # 6 left
        ]
    )
    rows = svc.post_invoice(inv)
    assert [(r["invoice_line"], r["product"], r["qty"], r["stock_amount"], r["amount"]) for r in rows] == [
        (1, "P1", D(4), D("2.00"), D("0.00")),
        (2, "S1", D(10), D(0), D("10.00")),
        (3, "P1", D(6), D("3.00"), D("0.00")),
    ]
    assert rows[0]["gl_account"] == "5000" and rows[0]["user"] == "ann" and str(rows[0]["invoice_date"]) == "2026-11-20"
    p1, s1 = stock.products_repo.get("P1"), stock.products_repo.get("S1")
    assert (p1["dAvgCost"], p1["dLastCost"]) == ("10.50", "10.50")
    assert (s1["dStdCost"], s1["dAvgCost"], s1["dLastCost"]) == ("9.00", "11.00", "11.00")
    assert svc.post_invoice(inv) == [] and len(fake.rows) == 3  # posted twice: nothing more
    assert [
        w["code"]
        for w in ca.warnings_of(inv, fake.rows, {"R1": REC}, {"P1": True, "S1": True}, "CAD", lambda r: (D(1), "CAD"))
    ] == ["qty_over_received"]


def test_a_reception_put_in_after_the_invoice_adjusts_it(stock, monkeypatch):
    inv = _inv([{"cCodeProduit": "P1", "dQuantite": "10", "dCoutUnitaire": "10.50", "iNoReception": "R1"}])
    draft = _inv([{"cCodeProduit": "P1", "dQuantite": "10", "dCoutUnitaire": "12", "iNoReception": "R1"}], "Draft", 8)
    _receive(stock, "R1", "P1", "10", "10")
    svc, fake = _service(stock, monkeypatch, REC, [inv, draft])
    rows = svc.post_reception("R1")
    assert [(r["invoice_no"], r["qty"], r["stock_amount"]) for r in rows] == [(7, D(10), D("5.00"))]
    assert svc.post_reception("R1") == []  # once
