"""DataLifecycle: the seed of a table replaced (the story of a demo scenario) and the rows of tables exported."""

import pytest

from powererp.modules.system import DataLifecycle


class Repo:
    def __init__(self):
        self.rows = []

    def replace_all(self, rows):
        self.rows = list(rows)

    def all(self):
        return list(self.rows)

    def clear(self):
        self.rows = []


def test_use_seed_replaces_the_seed_and_export_gives_it_back():
    life, orders, stock = DataLifecycle(), Repo(), Repo()
    life.add(orders, "prod_orders", [])
    life.add(stock, "inv_movements", [{"iNo": 1}])
    life.use_seed({"prod_orders": [{"iNo": 7}]})
    life.seed()
    assert orders.rows == [{"iNo": 7}] and stock.rows == [{"iNo": 1}]  # the other tables keep their seed
    orders.rows.append({"iNo": 8})
    assert life.export(("prod_orders",)) == {"prod_orders": [{"iNo": 7}, {"iNo": 8}]}
    life.seed()  # a reset goes back to the replaced seed, not to the rows of the moment
    assert orders.rows == [{"iNo": 7}]


def test_unknown_tables_are_refused():
    life = DataLifecycle()
    life.add(Repo(), "prod_orders", [])
    with pytest.raises(KeyError):
        life.use_seed({"nope": []})
    with pytest.raises(KeyError):
        life.export(("prod_orders", "nope"))


class CountedRepo(Repo):
    def count(self):
        return len(self.rows)


def test_has_data_looks_at_every_table_and_dataset():
    """The start-up seeds only when every table of the demo is empty (docs/decisions/0006)."""
    life, plain, counted = DataLifecycle(), Repo(), CountedRepo()
    documents = []
    life.add(plain, "gl", [{"cCode": "1"}])
    life.add(counted, "suppliers", [])
    life.add_dataset({"invoices": []}, lambda d: None, lambda: None, lambda: bool(documents))
    assert life.has_data() is False
    plain.rows = [{"cCode": "1"}]
    assert life.has_data() is True
    plain.rows, counted.rows = [], [{"cCode": "S"}]
    assert life.has_data() is True
    counted.rows = []
    documents.append(1)
    assert life.has_data() is True


def test_a_failed_reset_with_another_scenario_puts_the_memory_back():
    """The database is rolled back with the request: the snapshot and the scenario in memory too."""
    life, orders = DataLifecycle(), Repo()
    life.add(orders, "prod_orders", [{"iNo": 1}])
    life.scenarios("maple", ("maple", "purchasing"), lambda s: life.replace_snapshot({"prod_orders": [{"iNo": 2}]}))
    orders.replace_all = lambda rows: (_ for _ in ()).throw(RuntimeError("seed failed"))
    with pytest.raises(RuntimeError):
        life.reset("purchasing")
    assert life.scenario == "maple" and life.snapshot() == {"prod_orders": [{"iNo": 1}]}


def test_sync_follows_a_scenario_switched_by_another_process():
    """Several gunicorn workers: the scenario saved in the database wins over the one in memory."""
    life, orders = DataLifecycle(), Repo()
    life.add(orders, "prod_orders", [{"iNo": 1}])
    saved = {"value": "maple"}
    built = []

    def rebuild(scenario):
        built.append(scenario)
        return {"prod_orders": [{"iNo": 2}]}

    life.scenarios("maple", ("maple", "purchasing"), lambda s: None, stored=lambda: saved["value"], rebuild=rebuild)
    life.sync()
    assert built == [] and life.scenario == "maple"
    saved["value"] = "purchasing"  # another worker switched
    life.reset()  # a reset without a scenario reloads the saved one
    assert built == ["purchasing"] and life.scenario == "purchasing"
    assert orders.rows == [{"iNo": 2}]
    saved["value"] = "unknown"
    life.sync()
    assert life.scenario == "purchasing"
