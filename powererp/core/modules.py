"""The catalog of the modules a plan can unlock and of the limits a plan can set (docs/decisions/0038 section 5).

No module is free and nothing is "base": without an active plan no module opens, master data included. The operator
picks from this list in Platform > Plans; a screen of powererp/core/permissions.py names its module (`plan=`).

MODULE_REQUIRES is checked on the combined modules of an account when a subscription is activated: a module needs
the modules its posting code writes to (the supplier invoices post to the purchasing documents, which move stock).

LIMITS: the default of each limit when no write subscription of the account sets it; -1 = unlimited. The limits of
several subscriptions add up (an add-on "+5 branches" plan with no module works).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Module:
    key: str
    name_en: str
    name_fr: str


MODULES: tuple[Module, ...] = (
    Module("master", "Master data", "Données de base"),
    Module("gl", "General ledger", "Grand livre"),
    Module("ap", "Accounts payable", "Comptes fournisseurs"),
    Module("pur", "Purchasing", "Achats"),
    Module("ar", "Accounts receivable", "Comptes clients"),
    Module("sales", "Sales", "Ventes"),
    Module("quotes", "Quotes and sales orders", "Soumissions et commandes clients"),
    Module("inv", "Inventory", "Inventaire"),
    Module("prod", "Production", "Production"),
    Module("qa", "Quality", "Qualité"),
    Module("hr", "Human resources", "Ressources humaines"),
    Module("fa", "Fixed assets", "Immobilisations"),
    Module("proj", "Projects", "Projets"),
    Module("crm", "CRM", "GRC"),
    Module("rep", "Reports", "Rapports"),
)
MODULE_KEYS: tuple[str, ...] = tuple(m.key for m in MODULES)
MODULE_BY_KEY = {m.key: m for m in MODULES}

# module -> the modules it needs (every module needs master)
MODULE_REQUIRES: dict[str, tuple[str, ...]] = {
    **{m: ("master",) for m in MODULE_KEYS if m != "master"},
    "ap": ("master", "pur"),
    "pur": ("master", "inv"),
    "sales": ("master", "inv"),
    "prod": ("master", "inv"),
    "qa": ("master", "inv"),
}

# limit -> default (-1 = unlimited)
LIMITS: dict[str, int] = {
    "max_branches": 1,
    "max_companies": 1,
    "max_users": -1,
    "max_agent_keys": 2,
    "max_storage_mb": -1,
}
UNLIMITED = -1


def missing_requirement(modules: Iterable[str]) -> tuple[str, str] | None:
    """(module, the module it needs) for the first requirement the set does not hold, else None."""
    have = set(modules)
    for module in MODULE_KEYS:
        if module in have:
            for needed in MODULE_REQUIRES.get(module, ()):
                if needed not in have:
                    return module, needed
    return None


def combine_limits(snapshots: Iterable[Mapping[str, int]]) -> dict[str, int]:
    """The limits of several subscriptions: summed per key, any -1 = unlimited; a key none sets keeps its default."""
    total: dict[str, int] = {}
    for limits in snapshots:
        for key, value in (limits or {}).items():
            if key not in LIMITS:
                continue
            value = int(value)
            if total.get(key) == UNLIMITED or value == UNLIMITED:
                total[key] = UNLIMITED
            else:
                total[key] = total.get(key, 0) + value
    return {key: total.get(key, default) for key, default in LIMITS.items()}
