"""Variants of a template product (decision 0041 §3): POST /api/v1/items/<code>/variants generates the combinations of
values the template does not have yet. A variant is an ordinary product (its own code, stock, prices, barcode), a copy
of its template with one value of each attribute: documents, stock and pricing need no change."""

from __future__ import annotations

import copy
import itertools
from collections.abc import Callable
from typing import Any

from powererp import schemas as S
from powererp.core.errors import AppError
from powererp.core.values import text
from powererp.modules.common.forms import Row

from .masters import ProductService, combination_key

# find(attribute code) -> the attribute with its values, or None (ItemAttributeService.find)
FindAttribute = Callable[[str], Row | None]
MAX_VARIANTS = 500  # combinations made by one call


class VariantService:
    def __init__(self, products: ProductService, attributes: FindAttribute):
        self.products = products
        self.attributes = attributes

    def _wanted(self, attributes: Any) -> list[tuple[Row, list[Row]]]:
        """[(attribute, [values])] of the body {"SIZE": ["S", "M"], "COLOR": []} ([] = every value of the attribute),
        sorted by attribute code; 422 required / invalid_value / unknown_ref on `attributes`."""
        if not isinstance(attributes, dict) or not attributes:
            raise AppError("required", "attributes")
        out: list[tuple[Row, list[Row]]] = []
        for code, values in attributes.items():
            attr = self.attributes(text(code)) if text(code) else None
            if attr is None:
                raise AppError("unknown_ref", "attributes", detail=text(code))
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise AppError("invalid_value", "attributes", detail=attr["cCode"])
            known = {v["cCode"].upper(): v for v in attr.get("values", [])}
            if values:
                chosen = []
                for v in dict.fromkeys(x.strip().upper() for x in values if x.strip()):
                    if v not in known:
                        raise AppError("unknown_ref", "attributes", detail=f"{attr['cCode']}={v}")
                    chosen.append(known[v])
            else:
                chosen = sorted(attr.get("values", []), key=lambda x: (x.get("iSeq") or 0, x["cCode"].upper()))
            if not chosen:
                raise AppError("required", "attributes", detail=attr["cCode"])
            out.append((attr, chosen))
        out.sort(key=lambda p: p[0]["cCode"].upper())
        if len({a["cCode"].upper() for a, _v in out}) != len(out):
            raise AppError("duplicate", "attributes")
        return out

    def generate(self, template: str, attributes: Any) -> list[Row]:
        """Make the missing variants of the template for every combination of these values: code
        <template>-<value>-<value>... (attributes by code), descriptions the template's followed by the values'. The
        combinations the template already has are skipped. Answers the variants made (list rows)."""
        tpl = self.products.get(text(template))  # 404
        if not tpl.get("lTemplate"):
            raise AppError("invalid_value", "lTemplate", detail=f"{tpl['cCode']}: not a template")
        wanted = self._wanted(attributes)
        existing = {r.get("cCombinationKey") for r in self.products.variants_of(tpl["cCode"])}
        combos = list(itertools.product(*[[(a, v) for v in values] for a, values in wanted]))
        if len(combos) > MAX_VARIANTS:
            raise AppError("out_of_range", "attributes", detail=f"{len(combos)} > {MAX_VARIANTS}")
        made = []
        for combo in combos:
            values = [{"cAttribute": a["cCode"], "cValue": v["cCode"]} for a, v in combo]
            if combination_key(values) in existing:
                continue
            code = "-".join([tpl["cCode"], *(v["cCode"] for _a, v in combo)])
            if self.products.find(code) is not None:
                raise AppError("duplicate", "cCode", 409, detail=code)
            made.append(self.products.create_variant(self._payload(tpl, code, combo, values)))
        return [self.products.view(r, full=False) for r in made]

    @staticmethod
    def _payload(tpl: Row, code: str, combo: tuple[tuple[Row, Row], ...], values: list[Row]) -> Row:
        row = {k: copy.deepcopy(v) for k, v in tpl.items() if k in S.PRODUCT}
        fr = ", ".join(text(v.get("cDescFR")) or v["cCode"] for _a, v in combo)
        en = ", ".join(text(v.get("cDescEN")) or text(v.get("cDescFR")) or v["cCode"] for _a, v in combo)
        row.update(
            {
                "cCode": code,
                "lTemplate": False,
                "cTemplate": tpl["cCode"],
                "cUPC": "",
                "cDescFR": f"{text(tpl.get('cDescFR'))} {fr}".strip(),
                "cDescEN": f"{text(tpl.get('cDescEN')) or text(tpl.get('cDescFR'))} {en}".strip(),
                "lStocked": tpl.get("cStockType") == "physical",
                "lSellable": True,
                "lPurchasable": True,
                "lines": copy.deepcopy(tpl.get("lines", [])),
                "conversions": copy.deepcopy(tpl.get("conversions", [])),
                "variant_values": values,
            }
        )
        return row
