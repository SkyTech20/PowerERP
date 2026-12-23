"""Relational models. Import every module here so Alembic sees all the tables."""

from . import (
    crm,  # noqa: F401  (CRM: teams, stages, tags, lost reasons, UTM, leads; decision 0039 / 0041, wave V2)
    crm_automation,  # noqa: F401  (CRM assignment, scoring and web-to-lead settings; wave W2 task C)
    production,  # noqa: F401  (production reference lists)
    purchasing,  # noqa: F401  (purchase orders, receptions, invoices)
    quality,  # noqa: F401  (lot status, nonconformances)
    records,  # noqa: F401  (generic chatter and activities of any record; decision 0039 §2.1-2.2, wave V2)
    sales,  # noqa: F401  (company profile, customers)
    sales_quotes,  # noqa: F401  (quotes 09A with revisions, events, links, sales settings; decision 0041 §4, wave W3)
    stock,  # noqa: F401  (stock balances)
    views,  # noqa: F401  (saved views of the list screens; decision 0041 §2.3, wave W2 task B)
)
from .billing import (  # noqa: F401
    AccountSubscription,
    BillingEvent,
    CatalogCategory,
    CatalogFeature,
    CatalogHistory,
    CatalogModule,
    CheckoutSession,
    Plan,
    PlanFeature,
    PlanLimit,
    PlanModule,
    PlanPrice,
    PlanVersion,
    Purchase,
    SubscriptionEvent,
    SubscriptionItem,
    TrialHistory,
    UsageBucket,
    UsageEvent,
)
from .core import (  # noqa: F401
    Account,
    AccountExport,
    AgentKey,
    AgentKeyActivity,
    AuditEvent,
    Branch,
    Company,
    CompanyMailSettings,
    DocSequence,
    IdempotencyKey,
    LegacyDataset,
    MailLog,
    OutboxEvent,
    PolicyAcceptance,
    PolicyVersion,
    Role,
    RoleHistory,
    RolePermission,
    Setting,
    SignupRequest,
    User,
    UserBranch,
    UserCompany,
    UserToken,
)
from .master import SPECS  # noqa: F401
