"""Relational models. Import every module here so Alembic sees all the tables."""

from . import (
    crm,  # noqa: F401  (CRM: teams, stages, tags, lost reasons, UTM, leads; decision 0039 / 0041, wave V2)
    production,  # noqa: F401  (production reference lists)
    purchasing,  # noqa: F401  (purchase orders, receptions, invoices)
    quality,  # noqa: F401  (lot status, nonconformances)
    records,  # noqa: F401  (generic chatter and activities of any record; decision 0039 §2.1-2.2, wave V2)
    sales,  # noqa: F401  (company profile, customers)
    stock,  # noqa: F401  (stock balances)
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
