"""The demo data scenarios: maple products (the default), SkyAI (purchasing) or manufacturing (ERP_SCENARIO; no
screen switches them since decision 0044). The maple products company: tests/test_demo_maple.py."""

import pytest
from conftest import demo_data

from powererp import settings
from powererp.container import container_of
from powererp.core.errors import AppError
from powererp.seed.demo import DemoData, scenario_or_default


def _count(client, path):
    return client.get(path + "?limit=1000").get_json()["total"]


def test_the_scenarios(monkeypatch):
    assert scenario_or_default("Purchasing") == "purchasing"
    assert scenario_or_default("bogus") == "manufacturing"  # ERP_SCENARIO of the tests
    monkeypatch.delenv("ERP_SCENARIO")
    assert scenario_or_default("bogus") == scenario_or_default(None) == "maple"  # the default
    purchasing = DemoData.load("demo", "purchasing")
    assert purchasing.production == {} and purchasing.name.endswith(":purchasing")
    codes = {p["cCode"] for p in purchasing.inventory["products"]}
    assert "LAP-14I7" in codes and "PAIN-BL-675" not in codes  # no item of the production demo


def test_reset_switches_the_scenario(app, admin):
    lifecycle = container_of(app).get("lifecycle")
    assert (lifecycle.scenario, lifecycle.choices) == ("manufacturing", ("maple", "purchasing", "manufacturing"))
    products, recipes = _count(admin, "/api/products"), _count(admin, "/api/recipes")
    assert recipes > 0
    try:
        assert demo_data(app, "purchasing") == "purchasing"
        assert _count(admin, "/api/recipes") == 0 and _count(admin, "/api/work-centers") == 0
        assert _count(admin, "/api/products") < products
        assert _count(admin, "/api/purchase-orders") > 0
        assert settings.get_setting("demo_scenario") == "purchasing"  # kept for the next starts
        assert demo_data(app) == "purchasing"  # a reset without a scenario keeps the current one
        assert _count(admin, "/api/recipes") == 0
        with pytest.raises(AppError) as bad:
            demo_data(app, "bogus")
        assert (bad.value.code, bad.value.field) == ("invalid_choice", "scenario")
    finally:
        demo_data(app, "manufacturing")
    assert _count(admin, "/api/recipes") == recipes and _count(admin, "/api/products") == products


def test_the_demo_routes_are_gone(app, admin):
    """Decision 0044 (SaaS only): no screen nor route resets, clears or switches the demo data of a company; the
    onboarding loads it once into an empty company (tests/test_onboarding_demo.py)."""
    for method, url in (("get", "/api/demo"), ("post", "/api/reset"), ("post", "/api/clear")):
        assert getattr(admin, method)(url).status_code == 404, url
    assert not {"system.demo", "system.reset", "system.clear"} & {r.endpoint for r in app.url_map.iter_rules()}
    assert admin.get("/api/summary").status_code == 200  # the dashboard stays open to every user


def test_an_upgrade_keeps_the_scenario_the_database_was_seeded_with(app):
    """A database seeded before maple became the default (no scenario chosen in System settings) keeps its data:
    the scenario comes from the name of the dataset it was seeded with."""
    from powererp.factory import seeded_scenario

    before = settings.get_setting("dataset")
    try:
        settings.set_setting("dataset", "demo+history:manufacturing")
        assert seeded_scenario() == "manufacturing"
        settings.set_setting("dataset", "demo")  # older than the scenarios
        assert seeded_scenario() == ""
    finally:
        settings.set_setting("dataset", before)
