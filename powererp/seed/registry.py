"""The commercial registry of the online service (docs/decisions/0040 §1-§3, task T3): 6 categories, the 42 modules,
their features, the 5 tiers (Free, Team, Business, Industry, Enterprise) with a published plan version each, the
limits and quotas of every tier, and the base / seat / warehouse / run pack / onboarding prices with their Stripe
lookup keys.

seed(session) is idempotent and never replaces what an operator (or a client contract) owns:
- categories, modules and features: inserted when missing, never updated (the console edits them, 0040 §11);
- a tier: created when missing; a plan with the same code that is not a v2 tier (an operator's 0038 plan) is left
  alone (a warning); its published version is filled only while it holds no v2 feature: an empty version that no
  subscription is pinned to is filled in place (the FREE version 1 of migration 0052), else a new version is
  published and the old one retired. A published version that already has v2 features is never touched: a change of
  numbers is a new version made by the operator;
- prices: added to the version being filled, keyed by their lookup key; a negotiated price (account_id set) is never
  read nor written;
- the Free subscriptions of the 0052 backfill (no plan_version_id: "follow the published FREE version") are pinned to
  the published FREE version.

It runs at start-up (powererp/modules/capabilities.register, as the owner of the tables) in both tenancy modes: the
data changes nothing in single-tenant mode, where no plan is read.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from powererp.core import clock
from powererp.models import (
    AccountSubscription,
    CatalogCategory,
    CatalogFeature,
    CatalogModule,
    Plan,
    PlanFeature,
    PlanPrice,
    PlanVersion,
)

logger = logging.getLogger(__name__)

FREE, TEAM, BUSINESS, INDUSTRY, ENTERPRISE = "FREE", "TEAM", "BUSINESS", "INDUSTRY", "ENTERPRISE"
TIER_RANKS = {FREE: 0, TEAM: 1, BUSINESS: 2, INDUSTRY: 3, ENTERPRISE: 4}
SELF_SERVICE_TIERS = (FREE, TEAM, BUSINESS, INDUSTRY)
LEGACY_PREFIX = "legacy."  # the 0038 plan contents of migration 0052

# code, English, French, sort
CATEGORIES: tuple[tuple[str, str, str, int], ...] = (
    ("sales", "Sales", "Ventes", 1),
    ("finance", "Finance", "Finances", 2),
    ("people", "People and projects", "Personnes et projets", 3),
    ("supply", "Supply chain", "Chaîne d'approvisionnement", 4),
    ("commerce", "Commerce", "Commerce", 5),
    ("manufacturing", "Manufacturing", "Fabrication", 6),
)


@dataclass(frozen=True)
class ModuleSeed:
    id: str
    key: str
    category: str | None  # None: shared (account utilities, reports, approvals, API, Maestro)
    name_en: str
    name_fr: str
    lowest: str | None  # the lowest tier that holds it (higher tiers inherit); None: never sold (06)
    status: str = "released"  # unreleased: no business logic yet (shown "coming", never usable)
    technical: tuple[str, ...] = ()  # the keys of core/modules.py it maps onto (indicative)
    depends_on: tuple[str, ...] = ()
    internal: bool = False


U = "unreleased"
MODULES: tuple[ModuleSeed, ...] = (
    ModuleSeed("01", "company_settings", None, "Company settings", "Paramètres de l'entreprise", FREE),
    ModuleSeed("02", "users_roles", None, "Users and roles", "Utilisateurs et rôles", FREE),
    ModuleSeed(
        "03",
        "master_data",
        None,
        "Master data and migration",
        "Données de base et migration",
        FREE,
        technical=("master",),
    ),
    ModuleSeed("04", "documents", None, "Documents and history", "Documents et historique", FREE),
    ModuleSeed("05", "subscription", None, "Subscription and usage", "Abonnement et utilisation", FREE),
    ModuleSeed("06", "saas_console", None, "SkyTNT SaaS console", "Console SaaS SkyTNT", None, internal=True),
    ModuleSeed("07", "contacts_crm", "sales", "Contacts and CRM", "Contacts et GRC", FREE, technical=("crm", "master")),
    ModuleSeed(
        "08", "catalog_prices", "sales", "Catalog and prices", "Catalogue et prix", FREE, technical=("master", "sales")
    ),
    ModuleSeed(
        "09",
        "quotes_orders",
        "sales",
        "Quotes and sales orders",
        "Soumissions et commandes clients",
        FREE,
        technical=("quotes",),
        depends_on=("07", "08"),
    ),
    ModuleSeed(
        "10",
        "invoices_collections",
        "sales",
        "Invoices and collections",
        "Factures et encaissements",
        FREE,
        technical=("sales", "ar"),
        depends_on=("07", "08"),
    ),
    ModuleSeed(
        "11",
        "customer_portal",
        "sales",
        "Customer portal and acceptance",
        "Portail client et acceptation",
        TEAM,
        U,
        depends_on=("09",),
    ),
    ModuleSeed(
        "12",
        "marketing",
        "sales",
        "Marketing and campaigns",
        "Marketing et campagnes",
        TEAM,
        U,
        technical=("crm",),
        depends_on=("07",),
    ),
    ModuleSeed(
        "13",
        "purchasing",
        "supply",
        "Purchasing and suppliers",
        "Achats et fournisseurs",
        BUSINESS,
        technical=("pur",),
        depends_on=("14",),
    ),
    ModuleSeed(
        "14",
        "inventory",
        "supply",
        "Inventory and traceability",
        "Inventaire et traçabilité",
        BUSINESS,
        technical=("inv",),
    ),
    ModuleSeed(
        "15",
        "mobile_warehouse",
        "supply",
        "Mobile warehouse and pallets",
        "Entrepôt mobile et palettes",
        BUSINESS,
        U,
        technical=("inv",),
        depends_on=("14",),
    ),
    ModuleSeed(
        "16",
        "replenishment",
        "supply",
        "Replenishment",
        "Réapprovisionnement",
        BUSINESS,
        technical=("inv", "pur"),
        depends_on=("13", "14"),
    ),
    ModuleSeed(
        "17",
        "shipping",
        "supply",
        "Shipping and transport",
        "Expédition et transport",
        BUSINESS,
        U,
        technical=("inv",),
        depends_on=("14",),
    ),
    ModuleSeed(
        "18",
        "returns",
        "supply",
        "Returns and warranties",
        "Retours et garanties",
        BUSINESS,
        U,
        technical=("inv", "sales"),
        depends_on=("14",),
    ),
    ModuleSeed(
        "19",
        "receivables",
        "finance",
        "Accounts receivable",
        "Comptes clients",
        TEAM,
        U,
        technical=("ar",),
        depends_on=("10",),
    ),
    ModuleSeed(
        "20",
        "payables",
        "finance",
        "Accounts payable and OCR",
        "Comptes fournisseurs et ROC",
        BUSINESS,
        technical=("ap",),
        depends_on=("13",),
    ),
    ModuleSeed("21", "expenses", "finance", "Expenses and reimbursements", "Dépenses et remboursements", TEAM, U),
    ModuleSeed(
        "22", "ledger", "finance", "General ledger and taxes", "Grand livre et taxes", BUSINESS, technical=("gl", "fa")
    ),
    ModuleSeed(
        "23",
        "banking",
        "finance",
        "Banking and cash forecasts",
        "Banque et prévisions de trésorerie",
        BUSINESS,
        U,
        technical=("gl",),
        depends_on=("22",),
    ),
    ModuleSeed(
        "24",
        "budgets",
        "finance",
        "Budgets and profitability",
        "Budgets et rentabilité",
        BUSINESS,
        U,
        technical=("gl", "rep"),
        depends_on=("22",),
    ),
    ModuleSeed(
        "25",
        "bom",
        "manufacturing",
        "Bills of materials and engineering",
        "Nomenclatures et ingénierie",
        INDUSTRY,
        technical=("prod",),
        depends_on=("14",),
    ),
    ModuleSeed(
        "26",
        "routings",
        "manufacturing",
        "Routings and estimates",
        "Gammes et estimations",
        INDUSTRY,
        technical=("prod",),
        depends_on=("25",),
    ),
    ModuleSeed(
        "27",
        "mrp",
        "manufacturing",
        "Material requirements planning",
        "Planification des besoins matières",
        INDUSTRY,
        U,
        technical=("prod",),
        depends_on=("25",),
    ),
    ModuleSeed(
        "28",
        "scheduling",
        "manufacturing",
        "Scheduling and capacity",
        "Ordonnancement et capacité",
        INDUSTRY,
        technical=("prod",),
        depends_on=("26",),
    ),
    ModuleSeed(
        "29",
        "production",
        "manufacturing",
        "Production execution",
        "Exécution de la production",
        INDUSTRY,
        technical=("prod",),
        depends_on=("25",),
    ),
    ModuleSeed(
        "30",
        "quality",
        "manufacturing",
        "Quality and maintenance",
        "Qualité et maintenance",
        INDUSTRY,
        technical=("qa",),
        depends_on=("14",),
    ),
    ModuleSeed("31", "projects", "people", "Projects and tasks", "Projets et tâches", TEAM, technical=("proj",)),
    ModuleSeed("32", "time", "people", "Time and scheduling", "Temps et horaires", TEAM, U, technical=("proj",)),
    ModuleSeed("33", "hr", "people", "HR and leave", "RH et congés", TEAM, U, technical=("hr",)),
    ModuleSeed(
        "34",
        "recruitment",
        "people",
        "Recruitment and onboarding",
        "Recrutement et intégration",
        TEAM,
        U,
        technical=("hr",),
    ),
    ModuleSeed("35", "payroll", "people", "Payroll connector", "Connecteur de paie", BUSINESS, U),
    ModuleSeed(
        "36", "field_service", "people", "Support and field service", "Soutien et service sur le terrain", BUSINESS, U
    ),
    ModuleSeed(
        "37", "online_store", "commerce", "Website and online store", "Site web et boutique en ligne", BUSINESS, U
    ),
    ModuleSeed("38", "point_of_sale", "commerce", "Point of sale", "Point de vente", BUSINESS, U),
    ModuleSeed(
        "39", "reports", None, "Reports and dashboards", "Rapports et tableaux de bord", FREE, technical=("rep",)
    ),
    ModuleSeed("40", "approvals", None, "Automations and approvals", "Automatisations et approbations", TEAM),
    ModuleSeed("41", "external_api", None, "External API and integrations", "API externe et intégrations", BUSINESS),
    ModuleSeed("42", "maestro", None, "Sky AI Maestro", "Sky AI Maestro", FREE, U),  # integration done last (§12)
)
MODULE_BY_ID = {m.id: m for m in MODULES}


@dataclass(frozen=True)
class FeatureSeed:
    key: str
    module_id: str | None
    name_en: str
    name_fr: str
    lowest: str | None = None  # access features: the lowest tier (None: the module's)
    code: str = ""
    kind: str = "access"
    meter: str | None = None
    period: str = "none"
    technical: tuple[str, ...] = ()
    status: str | None = None  # None: the module's release status


# The named features of a module (0040 §2, 0041 §12.1); a module without one gets the access feature module.<id>
NAMED_FEATURES: tuple[FeatureSeed, ...] = (
    FeatureSeed(
        "sales.contacts", "07", "Contacts and customers", "Contacts et clients", FREE, technical=("crm", "master")
    ),
    FeatureSeed(
        "crm.basic", "07", "CRM: pipeline and activities", "GRC : pipeline et activités", FREE, technical=("crm",)
    ),
    FeatureSeed(
        "crm.advanced",
        "07",
        "CRM: import, merge, assignment, scoring",
        "GRC : import, fusion, attribution",
        TEAM,
        technical=("crm",),
    ),
    FeatureSeed(
        "sales.catalog", "08", "Catalog and base prices", "Catalogue et prix de base", FREE, technical=("master",)
    ),
    FeatureSeed(
        "sales.pricing_advanced",
        "08",
        "Price lists, variants and dated prices",
        "Listes de prix, variantes et prix datés",
        TEAM,
        technical=("sales",),
    ),
    FeatureSeed("sales.quotes", "09", "Quotes", "Soumissions", FREE, code="09A", technical=("quotes",)),
    FeatureSeed(
        "sales.quote_links",
        "09",
        "Quote acceptance links",
        "Liens d'acceptation des soumissions",
        TEAM,
        code="09A",
        technical=("quotes",),
    ),  # per-recipient links of a sent quote (0041 §4.5); released apart from the portal (11)
    FeatureSeed("sales.orders", "09", "Sales orders", "Commandes clients", TEAM, code="09B", technical=("quotes",)),
    FeatureSeed(
        "sales.reservations",
        "09",
        "Reservations and shortages",
        "Réservations et pénuries",
        BUSINESS,
        technical=("quotes", "inv"),
    ),
    FeatureSeed("sales.invoices", "10", "Sales invoices", "Factures de vente", FREE, technical=("sales",)),
    FeatureSeed("ar.payments", "10", "Payments and allocation", "Paiements et imputation", FREE, technical=("ar",)),
    FeatureSeed(
        "sales.recurring_invoices", "10", "Recurring invoices", "Factures récurrentes", TEAM, technical=("sales",)
    ),
    FeatureSeed("sales.portal", "11", "Customer portal", "Portail client", TEAM),
    FeatureSeed(
        "sales.campaigns", "12", "Campaigns and consent", "Campagnes et consentement", TEAM, technical=("crm",)
    ),
    FeatureSeed(
        "finance.receivables",
        "19",
        "Aging, statements and reminders",
        "Âge des comptes, relevés et relances",
        TEAM,
        technical=("ar",),
    ),
    *(
        FeatureSeed(
            f"agent.A{n}",
            "42",
            f"Maestro agent A{n}",
            f"Agent Maestro A{n}",
            FREE if n == 1 else TEAM if n <= 3 else BUSINESS if n <= 6 else INDUSTRY,
        )
        for n in range(1, 10)
    ),
)
# the numbers of a plan (value -1 = unlimited)
NUMBER_FEATURES: tuple[FeatureSeed, ...] = (
    FeatureSeed("limit.seats", None, "Internal seats", "Sièges internes", kind="limit"),
    FeatureSeed("limit.warehouses", None, "Warehouses", "Entrepôts", kind="limit"),
    FeatureSeed("limit.branches", None, "Branches", "Établissements", kind="limit"),
    FeatureSeed("limit.companies", None, "Companies per account", "Entreprises par compte", kind="limit"),
    FeatureSeed("limit.contacts", "07", "Active contacts", "Contacts actifs", kind="limit"),
    FeatureSeed("limit.agent_keys", "41", "Agent keys", "Clés d'agent", kind="limit"),
    FeatureSeed("limit.ai_agents", "42", "Maestro agents", "Agents Maestro", kind="limit"),
    FeatureSeed(
        "quota.quotes_month",
        "09",
        "New quotes per month",
        "Nouvelles soumissions par mois",
        kind="quota",
        meter="quotes",
        period="month",
    ),
    FeatureSeed(
        "quota.invoices_month",
        "10",
        "Issued invoices per month",
        "Factures émises par mois",
        kind="quota",
        meter="invoices",
        period="month",
    ),
    FeatureSeed(
        "quota.ai_runs_month",
        "42",
        "AI runs per month",
        "Exécutions IA par mois",
        kind="quota",
        meter="ai_runs",
        period="month",
    ),
    FeatureSeed(
        "trial.ai_runs_total",
        "42",
        "AI runs of the trial",
        "Exécutions IA de l'essai",
        kind="quota",
        meter="ai_runs",
        period="trial",
    ),
)

_WITH_NAMED = {f.module_id for f in NAMED_FEATURES}


def module_features() -> tuple[FeatureSeed, ...]:
    """module.<id> for every module without a named feature (06 included: it is never granted, but a plan that
    named it would still find it unavailable)."""
    return tuple(
        FeatureSeed(f"module.{m.id}", m.id, m.name_en, m.name_fr, m.lowest, technical=m.technical)
        for m in MODULES
        if m.id not in _WITH_NAMED
    )


def features() -> tuple[FeatureSeed, ...]:
    return (*module_features(), *NAMED_FEATURES, *NUMBER_FEATURES)


# limit / quota -> value per tier (FREE, TEAM, BUSINESS, INDUSTRY); -1 = unlimited, absent = not included
NUMBERS: dict[str, tuple[int | None, int | None, int | None, int | None]] = {
    "limit.seats": (1, 5, 10, 20),
    "limit.warehouses": (1, 1, 2, 5),  # answered 2026-12-22: per plan, the seed uses 1 for Free and Team
    "limit.branches": (1, -1, -1, -1),
    "limit.companies": (1, 1, 1, 1),
    "limit.contacts": (100, -1, -1, -1),
    "limit.agent_keys": (2, 2, 5, 10),  # not in the spec: 0038's default (2) on Free / Team
    "limit.ai_agents": (1, 3, 6, 9),
    "quota.quotes_month": (10, -1, -1, -1),
    "quota.invoices_month": (5, -1, -1, -1),
    "quota.ai_runs_month": (3, 100, 500, 1500),
    "trial.ai_runs_total": (None, None, 30, None),  # the Business trial (0040 §5)
}


@dataclass(frozen=True)
class TierSeed:
    code: str
    name_en: str
    name_fr: str
    kind: str = "tier"
    self_service: bool = True
    trial_days: int = 0
    assisted_onboarding: bool = False
    desc_en: str = ""
    desc_fr: str = ""


TIERS: tuple[TierSeed, ...] = (
    TierSeed(FREE, "Free", "Gratuit", desc_en="Sales Essentials, for good", desc_fr="L'essentiel des ventes, gratuit"),
    TierSeed(
        TEAM,
        "Team",
        "Équipe",
        desc_en="Sales, Finance Essentials, People and projects",
        desc_fr="Ventes, finances essentielles, personnes et projets",
    ),
    TierSeed(
        BUSINESS,
        "Business",
        "Opérations",
        trial_days=30,
        desc_en="Finance, supply chain and commerce",
        desc_fr="Finances, chaîne d'approvisionnement et commerce",
    ),
    TierSeed(
        INDUSTRY,
        "Industry",
        "Industrie",
        assisted_onboarding=True,
        desc_en="Manufacturing included",
        desc_fr="Fabrication incluse",
    ),
    TierSeed(
        ENTERPRISE,
        "Enterprise",
        "Entreprise",
        kind="enterprise",
        self_service=False,
        desc_en="Written quote: negotiated entitlements",
        desc_fr="Soumission écrite : droits négociés",
    ),
)


@dataclass(frozen=True)
class PriceSeed:
    purpose: str  # base, seat, warehouse, run_pack, onboarding
    interval: str | None  # month, year; None: one time
    amount: str
    lookup_key: str | None


def _recurring(code: str, purpose: str, month: str, year: str) -> tuple[PriceSeed, ...]:
    key = code.lower()
    return (
        PriceSeed(purpose, "month", month, f"{key}_{purpose}_month_v1"),
        PriceSeed(purpose, "year", year, f"{key}_{purpose}_year_v1"),
    )


# CAD before tax (0040 §1): annual = 10 x monthly; run pack 100 runs CAD 29 on the paid tiers; onboarding one-time
PRICES: dict[str, tuple[PriceSeed, ...]] = {
    # Free: CAD 0 (shown by the plan picker, never sent to Stripe: no lookup key)
    FREE: (PriceSeed("base", "month", "0.00", None), PriceSeed("base", "year", "0.00", None)),
    TEAM: (
        *_recurring(TEAM, "base", "79.00", "790.00"),
        *_recurring(TEAM, "seat", "15.00", "150.00"),
        PriceSeed("run_pack", None, "29.00", "team_run_pack_v1"),
        PriceSeed("onboarding", None, "490.00", "team_onboarding_v1"),
    ),
    BUSINESS: (
        *_recurring(BUSINESS, "base", "249.00", "2490.00"),
        *_recurring(BUSINESS, "seat", "20.00", "200.00"),
        *_recurring(BUSINESS, "warehouse", "39.00", "390.00"),
        PriceSeed("run_pack", None, "29.00", "business_run_pack_v1"),
        PriceSeed("onboarding", None, "1990.00", "business_onboarding_v1"),
    ),
    INDUSTRY: (
        *_recurring(INDUSTRY, "base", "599.00", "5990.00"),
        *_recurring(INDUSTRY, "seat", "25.00", "250.00"),
        *_recurring(INDUSTRY, "warehouse", "39.00", "390.00"),
        PriceSeed("run_pack", None, "29.00", "industry_run_pack_v1"),
        PriceSeed("onboarding", None, "5000.00", "industry_onboarding_v1"),  # "from 5,000": assisted, required
    ),
    ENTERPRISE: (),  # written quote: negotiated prices only (account_id set by the operator)
}
RUN_PACK_RUNS = 100
PRICE_LABELS = {
    "base": ("Subscription", "Abonnement"),
    "seat": ("Extra seat", "Siège supplémentaire"),
    "warehouse": ("Extra warehouse", "Entrepôt supplémentaire"),
    "run_pack": ("Run pack (100 AI runs)", "Bloc de 100 exécutions IA"),
    "onboarding": ("Onboarding", "Accompagnement au démarrage"),
}
INTERVAL_LABELS = {"month": (" (monthly)", " (mensuel)"), "year": (" (yearly)", " (annuel)"), None: ("", "")}


def tier_features(code: str) -> dict[str, int | None]:
    """The features of the published version of a tier: {key: None (access) | number}. Enterprise: none (the
    operator records the signed entitlements, never "everything" from the label alone: QA-39)."""
    if code not in SELF_SERVICE_TIERS:
        return {}
    rank = TIER_RANKS[code]
    out: dict[str, int | None] = {}
    for f in features():
        if f.kind != "access":
            continue
        lowest = f.lowest or (MODULE_BY_ID[f.module_id].lowest if f.module_id else None)
        module = MODULE_BY_ID.get(f.module_id or "")
        if lowest is None or (module is not None and module.internal):
            continue  # 06: never granted by a plan
        if TIER_RANKS[lowest] <= rank:
            out[f.key] = None
    for key, values in NUMBERS.items():
        value = values[rank]
        if value is not None:
            out[key] = value
    return out


# ---------------------------------------------------------------- the seed


def seed(s: Any) -> dict[str, int]:
    """Insert what is missing (see the top). Returns counts (for the log); a second run returns zeros."""
    now = clock.utcnow()
    counts = {"categories": 0, "modules": 0, "features": 0, "plans": 0, "versions": 0, "prices": 0, "pinned": 0}
    counts["categories"] = _insert_missing(
        s,
        CatalogCategory,
        [{"code": c, "name_en": en, "name_fr": fr, "sort": sort} for c, en, fr, sort in CATEGORIES],
        "code",
    )
    counts["modules"] = _insert_missing(
        s,
        CatalogModule,
        [
            {
                "id": m.id,
                "key": m.key,
                "category_code": m.category,
                "name_en": m.name_en,
                "name_fr": m.name_fr,
                "release_status": m.status,
                "internal": m.internal,
                "depends_on": list(m.depends_on),
                "sort": int(m.id),
            }
            for m in MODULES
        ],
        "id",
    )
    rows = []
    for n, f in enumerate(features()):
        module = MODULE_BY_ID.get(f.module_id or "")
        rows.append(
            {
                "key": f.key,
                "module_id": f.module_id,
                "code": f.code,
                "name_en": f.name_en,
                "name_fr": f.name_fr,
                "kind": f.kind,
                "meter": f.meter,
                "period": f.period,
                "technical_keys": list(f.technical),
                "release_status": f.status or (module.status if module is not None else "released"),
                "sort": n + 1,
            }
        )
    counts["features"] = _insert_missing(s, CatalogFeature, rows, "key")
    for tier in TIERS:
        _seed_tier(s, tier, now, counts)
    counts["pinned"] = _pin_free_rows(s)
    return counts


def _insert_missing(s: Any, model: Any, rows: list[dict[str, Any]], key: str) -> int:
    if not rows:
        return 0
    stmt = pg_insert(model).values(rows).on_conflict_do_nothing(index_elements=[key]).returning(getattr(model, key))
    return len(s.execute(stmt).all())


def _seed_tier(s: Any, tier: TierSeed, now: Any, counts: dict[str, int]) -> None:
    plan = s.execute(select(Plan.id, Plan.kind, Plan.tier_rank).where(Plan.code == tier.code)).first()
    rank = TIER_RANKS[tier.code]
    if plan is not None and (plan.kind != tier.kind or plan.tier_rank != rank):
        logger.warning("PowerERP: the plan %s exists and is not a v2 tier: the registry seed leaves it", tier.code)
        return
    if plan is None and _rank_taken(s, tier.kind, rank):
        logger.warning("PowerERP: another plan holds tier rank %s: the registry seed leaves %s", rank, tier.code)
        return
    attrs = {
        "name_en": tier.name_en,
        "name_fr": tier.name_fr,
        "desc_en": tier.desc_en,
        "desc_fr": tier.desc_fr,
        "kind": tier.kind,
        "tier_rank": rank,
        "self_service": tier.self_service,
        "assisted_onboarding": tier.assisted_onboarding,
        "trial_days": tier.trial_days,
        "trial_eligible": tier.trial_days > 0,
        "public": True,
        "active": True,
        "sort": rank,
    }
    if plan is None:
        plan_id = s.execute(insert(Plan).values(code=tier.code, **attrs).returning(Plan.id)).scalar_one()
        counts["plans"] += 1
    else:
        plan_id = plan.id
    published = s.execute(
        select(PlanVersion.id, PlanVersion.version).where(
            PlanVersion.plan_id == plan_id, PlanVersion.status == "published"
        )
    ).first()
    if published is not None and _has_v2_features(s, published.id):
        return  # seeded already, or the operator's: a change of numbers is a new version (0040 §3)
    if plan is not None:
        s.execute(update(Plan).where(Plan.id == plan_id).values(updated_at=now, **attrs))
    if published is not None and not _has_features(s, published.id) and not _pinned(s, published.id):
        version_id = published.id  # the empty version 1 of migration 0052 (FREE): filled in place
    else:
        last = s.scalar(select(func.max(PlanVersion.version)).where(PlanVersion.plan_id == plan_id)) or 0
        if published is not None:
            s.execute(
                update(PlanVersion).where(PlanVersion.id == published.id).values(status="retired", effective_to=now)
            )
        version_id = s.execute(
            insert(PlanVersion)
            .values(plan_id=plan_id, version=last + 1, status="published", effective_from=now, published_at=now)
            .returning(PlanVersion.id)
        ).scalar_one()
        counts["versions"] += 1
    values = tier_features(tier.code)
    if values:
        s.execute(
            pg_insert(PlanFeature)
            .values([{"plan_version_id": version_id, "feature_key": k, "value": v} for k, v in values.items()])
            .on_conflict_do_nothing()
        )
    for n, price in enumerate(PRICES[tier.code]):
        if _price_exists(s, plan_id, version_id, price):
            continue
        en, fr = PRICE_LABELS[price.purpose]
        ien, ifr = INTERVAL_LABELS[price.interval]
        s.execute(
            insert(PlanPrice).values(
                plan_id=plan_id,
                plan_version_id=version_id,
                interval_unit=price.interval,
                interval_count=1 if price.interval else None,  # NULL explicitly for one-time (0040 notes)
                amount=Decimal(price.amount),
                currency="CAD",
                label_en=en + ien,
                label_fr=fr + ifr,
                active=True,
                sort=n + 1,
                purpose=price.purpose,
                billing="recurring" if price.interval else "one_time",
                effective_from=now,
                tax_behavior="exclusive",
                stripe_lookup_key=price.lookup_key,
            )
        )
        counts["prices"] += 1


def _rank_taken(s: Any, kind: str, rank: int) -> bool:
    return kind == "tier" and s.scalar(select(Plan.id).where(Plan.kind == "tier", Plan.tier_rank == rank)) is not None


def _has_features(s: Any, version_id: int) -> bool:
    return (
        s.scalar(select(PlanFeature.feature_key).where(PlanFeature.plan_version_id == version_id).limit(1)) is not None
    )


def _has_v2_features(s: Any, version_id: int) -> bool:
    q = select(PlanFeature.feature_key).where(
        PlanFeature.plan_version_id == version_id, ~PlanFeature.feature_key.startswith(LEGACY_PREFIX)
    )
    return s.scalar(q.limit(1)) is not None


def _pinned(s: Any, version_id: int) -> bool:
    q = select(AccountSubscription.id).where(AccountSubscription.plan_version_id == version_id).limit(1)
    return s.scalar(q) is not None


def _price_exists(s: Any, plan_id: int, version_id: int, price: PriceSeed) -> bool:
    if price.lookup_key:
        q = select(PlanPrice.id).where(PlanPrice.stripe_lookup_key == price.lookup_key)
    else:
        q = select(PlanPrice.id).where(
            PlanPrice.plan_id == plan_id,
            PlanPrice.plan_version_id == version_id,
            PlanPrice.purpose == price.purpose,
            PlanPrice.account_id.is_(None),
            (PlanPrice.interval_unit == price.interval) if price.interval else PlanPrice.interval_unit.is_(None),
        )
    return s.scalar(q.limit(1)) is not None


def _pin_free_rows(s: Any) -> int:
    """The Free rows of the 0052 backfill follow the published FREE version: pinned to it (0040 implementation
    notes of wave 4)."""
    free = s.execute(
        select(PlanVersion.id, PlanVersion.plan_id)
        .join(Plan, Plan.id == PlanVersion.plan_id)
        .where(Plan.code == FREE, PlanVersion.status == "published")
    ).first()
    if free is None:
        return 0
    result = s.execute(
        update(AccountSubscription)
        .where(
            AccountSubscription.plan_id == free.plan_id,
            AccountSubscription.kind == "tier",
            AccountSubscription.plan_version_id.is_(None),
        )
        .values(plan_version_id=free.id)
    )
    return int(result.rowcount or 0)
