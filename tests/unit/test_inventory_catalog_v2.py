"""Unit tests of catalog v2 (decision 0041 §3): barcodes, variants, the archive check, costs behind a permission."""

import pytest

from powererp.core.errors import AppError, NotFound
from powererp.modules.catalog import ItemAttributeService
from powererp.modules.common.registry import ReferenceRegistry
from powererp.modules.inventory import barcodes
from powererp.modules.inventory.masters import ProductService, combination_key, without_costs
from powererp.modules.inventory.variants import VariantService
from tests.unit.helpers import memory


def code_of(fn, *args):
    with pytest.raises(AppError) as e:
        fn(*args)
    return e.value.code, e.value.field, e.value.status


@pytest.fixture
def catalog():
    """Products, the attributes COLOR (RED, BLUE) and SIZE (S, M, L) and the references between them."""
    references = ReferenceRegistry()
    attributes = ItemAttributeService(memory([]), references)
    attributes.create(
        {"cCode": "COLOR", "cDescFR": "Couleur", "values": [{"cCode": "RED", "cDescFR": "Rouge"}, {"cCode": "BLUE"}]}
    )
    attributes.create({"cCode": "SIZE", "cDescFR": "Taille", "values": [{"cCode": c} for c in ("S", "M", "L")]})
    refs = {
        "categories": memory([{"cCode": "HW"}]).get,
        "uom": memory([{"cCode": "UN"}]).get,
        "tax_groups": memory([]).get,
        "warehouses": memory([]).get,
        "suppliers": lambda: [{"cCode": "LUM"}],
        "attribute_value": attributes.value,
    }
    products = ProductService(memory([]), refs)
    references.register("item_attribute", products.uses_attribute)
    references.register("item_attribute_value", products.uses_attribute_value)
    return {"products": products, "attributes": attributes, "variants": VariantService(products, attributes.find)}


def test_gtin_check_digits():
    assert [barcodes.is_gtin(c) for c in ("4006381333931", "036000291452", "96385074", "10012345678902")] == [True] * 4
    assert not any(barcodes.is_gtin(c) for c in ("4006381333932", "4006381333", "", "40063813339٣1", "ABCDEFGH"))
    assert barcodes.check_digit("400638133393") == 1 and barcodes.normalize(" 4006381 333931 ") == "4006381333931"


def test_barcode_rules(catalog):
    products = catalog["products"]
    assert products.create({"cCode": "A", "cDescFR": "a", "cUPC": "4006381 333931"})["cUPC"] == "4006381333931"
    assert code_of(products.create, {"cCode": "B", "cDescFR": "b", "cUPC": "4006381333931"}) == (
        "duplicate",
        "cUPC",
        409,
    )
    assert code_of(products.create, {"cCode": "B", "cDescFR": "b", "cUPC": "123"}) == ("invalid_value", "cUPC", 422)
    assert products.update(["A"], {"cDescFR": "again"})["cUPC"] == "4006381333931"  # its own barcode: fine
    assert products.by_barcode("4006381333931")["cCode"] == "A"
    with pytest.raises(NotFound):
        products.by_barcode("036000291452")


def test_combination_key_is_sorted_by_attribute():
    values = [{"cAttribute": "SIZE", "cValue": "M"}, {"cAttribute": "color", "cValue": "RED"}]
    assert combination_key(values) == "color=RED;SIZE=M"


def test_template_and_variants(catalog):
    products, variants = catalog["products"], catalog["variants"]
    tpl = products.create({"cCode": "TEE", "cDescFR": "T-shirt", "lTemplate": True, "dPrice1": "20"})
    assert (tpl["lStocked"], tpl["lSellable"], tpl["lPurchasable"]) == (False, False, False)
    made = variants.generate("tee", {"SIZE": ["m", "L"], "COLOR": ["RED"]})
    assert [v["cCode"] for v in made] == ["TEE-RED-M", "TEE-RED-L"]
    assert made[0]["cDescFR"] == "T-shirt Rouge, M" and made[0]["dPrice1"] == "20"
    assert variants.generate("TEE", {"SIZE": ["M"], "COLOR": ["RED"]}) == []  # exists already
    assert [v["cCode"] for v in variants.generate("TEE", {"SIZE": [], "COLOR": ["BLUE"]})] == [
        "TEE-BLUE-S",
        "TEE-BLUE-M",
        "TEE-BLUE-L",
    ]
    assert code_of(variants.generate, "TEE", {"SIZE": ["XL"]}) == ("unknown_ref", "attributes", 422)
    assert code_of(variants.generate, "TEE", {"FIT": []}) == ("unknown_ref", "attributes", 422)
    assert code_of(variants.generate, "TEE", {"SIZE": "M"}) == ("invalid_value", "attributes", 422)
    assert code_of(variants.generate, "TEE", []) == ("required", "attributes", 422)
    assert code_of(variants.generate, "TEE-RED-M", {"SIZE": []}) == ("invalid_value", "lTemplate", 422)
    twin = {
        "cCode": "TEE-X",
        "cDescFR": "x",
        "cTemplate": "TEE",
        "variant_values": [{"cAttribute": "size", "cValue": "m"}, {"cAttribute": "color", "cValue": "red"}],
    }
    assert code_of(products.create, twin) == ("duplicate", "variant_values", 409)
    assert code_of(products.create, {**twin, "variant_values": []}) == ("required", "variant_values", 422)
    assert code_of(products.create, {**twin, "cTemplate": "NOPE"}) == ("unknown_ref", "cTemplate", 422)
    assert code_of(products.create, {**twin, "cTemplate": "TEE-RED-M"}) == ("invalid_value", "cTemplate", 422)
    assert code_of(products.create, {**twin, "lTemplate": True}) == ("invalid_value", "lTemplate", 422)
    # what the variants hold back
    assert code_of(products.update, ["TEE"], {"lTemplate": False}) == ("in_use", "lTemplate", 409)
    assert code_of(products.delete, ["TEE"])[0] == "in_use"
    assert code_of(catalog["attributes"].delete, ["SIZE"])[0] == "in_use"
    attrs = catalog["attributes"]
    assert code_of(attrs.update, ["SIZE"], {"values": [{"cCode": "S"}, {"cCode": "L"}]}) == ("in_use", "values", 409)
    assert attrs.update(["COLOR"], {"values": [{"cCode": "RED"}, {"cCode": "BLUE"}, {"cCode": "GREEN"}]})


def test_for_new_line_is_the_archive_check(catalog):
    products = catalog["products"]
    products.create({"cCode": "OLD", "cDescFR": "old", "cStatus": "discontinued"})
    products.create({"cCode": "OK", "cDescFR": "ok"})
    products.create({"cCode": "TPL", "cDescFR": "tpl", "lTemplate": True})
    assert products.for_new_line("ok")["cCode"] == "OK"
    assert code_of(products.for_new_line, "OLD") == ("inactive", "cProduct", 422)
    assert code_of(products.for_new_line, "TPL", "lines") == ("invalid_value", "lines", 422)
    assert code_of(products.for_new_line, "NOPE") == ("unknown_ref", "cProduct", 422)
    assert code_of(products.for_new_line, "") == ("required", "cProduct", 422)


def test_costs_are_left_out_and_kept_without_the_permission(catalog):
    products = catalog["products"]
    products.create(
        {"cCode": "P", "cDescFR": "p", "dStdCost": "4", "lines": [{"cSupplierCode": "LUM", "dPurchasePrice": "3"}]}
    )
    products.can_see_cost = lambda: False
    seen = products.view(products.get("P"))
    assert "dStdCost" not in seen and "dPurchasePrice" not in seen["lines"][0]
    row = products.update(["P"], {"dStdCost": "", "lines": [{"cSupplierCode": "lum"}]})
    assert row["dStdCost"] == "4" and row["lines"][0]["dPurchasePrice"] == "3"
    assert products.create({"cCode": "Q", "cDescFR": "q", "dStdCost": "9"})["dStdCost"] == ""
    full = {"dAvgCost": "1", "dMarginPct": "2", "stock": [{"cWarehouse": "W1", "dValue": "5", "dQtyOnHand": "1"}]}
    assert without_costs(full) == {"stock": [{"cWarehouse": "W1", "dQtyOnHand": "1"}]}


def test_attribute_codes(catalog):
    attrs = catalog["attributes"]
    assert code_of(attrs.create, {"cCode": "A=B", "cDescFR": "x"}) == ("invalid_value", "cCode", 422)
    assert code_of(attrs.create, {"cCode": "FIT", "cDescFR": ""}) == ("required", "cDescFR", 422)
    bad = {"cCode": "FIT", "cDescFR": "x", "values": [{"cCode": "A;B"}]}
    assert code_of(attrs.create, bad) == ("invalid_value", "values", 422)
    assert attrs.value("size", "m") is not None and attrs.value("SIZE", "XL") is None and attrs.value("", "M") is None
