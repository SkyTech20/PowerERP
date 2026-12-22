"""The plan recommended by the onboarding from the needs of a company (docs/decisions/0040 §10): a suggestion only, it
never buys or starts anything (the plan picker does, on the owner's click).

The rule follows the categories of 0040 §2: each need belongs to a customer category and has the lowest tier whose
categories include it (Free: Sales Essentials; Team: full Sales, Finance Essentials, People and projects; Business:
the rest of Finance, Supply chain, Commerce; Industry: Manufacturing). The staff range gives the seats: a tier whose
included seats are fewer is kept with extra seats, except Free, which sells none (Team is recommended then). Industry
starts with the assisted onboarding. Needs whose modules are not released yet (online store, point of sale) are listed
as "coming": they never decide the plan on their own.

    recommend(["quotes", "inventory"], "6-10")
    -> {"plan": "BUSINESS", "categories": ["sales", "supply"], "seats": 10, "extraSeats": 0, "assisted": False,
        "needs": {"quotes": "FREE", "inventory": "BUSINESS"}, "coming": []}
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

TIERS = ("FREE", "TEAM", "BUSINESS", "INDUSTRY")  # tier_rank 0..3
SEATS_INCLUDED = {"FREE": 1, "TEAM": 5, "BUSINESS": 10, "INDUSTRY": 20}
CATEGORIES = ("sales", "finance", "people", "supply", "commerce", "manufacturing")  # 0040 §2, in this order
# need -> (category, lowest tier, released)
NEEDS: dict[str, tuple[str, str, bool]] = {
    "contacts": ("sales", "FREE", True),  # 07 contacts and CRM
    "quotes": ("sales", "FREE", True),  # 09A quotes
    "invoicing": ("sales", "FREE", True),  # 10 invoices and collections
    "sales_orders": ("sales", "TEAM", True),  # 09B sales orders, deliveries
    "receivables": ("finance", "TEAM", True),  # 19 accounts receivable
    "accounting": ("finance", "BUSINESS", True),  # 22 general ledger and taxes
    "projects": ("people", "TEAM", True),  # 31-32 projects, time
    "hr": ("people", "TEAM", True),  # 33-34
    "purchasing": ("supply", "BUSINESS", True),  # 13
    "inventory": ("supply", "BUSINESS", True),  # 14-17
    "online_store": ("commerce", "BUSINESS", False),  # 37 (unreleased)
    "point_of_sale": ("commerce", "BUSINESS", False),  # 38 (unreleased)
    "manufacturing": ("manufacturing", "INDUSTRY", True),  # 25-29
    "quality": ("manufacturing", "INDUSTRY", True),  # 30
}
STAFF_RANGES = {"1": 1, "2-5": 5, "6-10": 10, "11-20": 20, "21-50": 50, "51+": 51}  # range -> seats wanted
INDUSTRIES = (
    "services",
    "retail",
    "wholesale",
    "manufacturing",
    "food",
    "construction",
    "agriculture",
    "transport",
    "technology",
    "other",
)


def _rank(code: str) -> int:
    return TIERS.index(code)


def recommend(needs: Iterable[str], staff_range: str = "1") -> dict[str, Any]:
    """The recommended tier for these needs and staff (unknown needs are ignored; an unknown staff range is 1)."""
    known = [n for n in dict.fromkeys(needs) if n in NEEDS]
    seats = STAFF_RANGES.get(staff_range, 1)
    plan = "FREE"
    for n in known:
        _cat, tier, released = NEEDS[n]
        if released and _rank(tier) > _rank(plan):
            plan = tier
    if plan == "FREE" and seats > SEATS_INCLUDED["FREE"]:
        plan = "TEAM"  # Free has one seat and sells none
    cats = {NEEDS[n][0] for n in known}
    return {
        "plan": plan,
        "categories": [c for c in CATEGORIES if c in cats],
        "seats": seats,
        "extraSeats": max(0, seats - SEATS_INCLUDED[plan]),
        "assisted": plan == "INDUSTRY",
        "needs": {n: NEEDS[n][1] for n in known},
        "coming": [n for n in known if not NEEDS[n][2]],
    }


__all__ = ["CATEGORIES", "INDUSTRIES", "NEEDS", "SEATS_INCLUDED", "STAFF_RANGES", "TIERS", "recommend"]
