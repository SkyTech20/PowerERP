"""Relational models. Import every module here so Alembic sees all the tables."""

from . import (
    production,  # noqa: F401  (production reference lists)
    purchasing,  # noqa: F401  (purchase orders, receptions, invoices)
    quality,  # noqa: F401  (lot status, nonconformances)
    sales,  # noqa: F401  (company profile, customers)
    stock,  # noqa: F401  (stock balances)
)
from .billing import (  # noqa: F401
    AccountSubscription,
    Plan,
    PlanLimit,
    PlanModule,
    PlanPrice,
    SubscriptionEvent,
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
