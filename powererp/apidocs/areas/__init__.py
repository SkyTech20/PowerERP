"""The hand-written part of the API documentation, one module per part of the ERP (decision 0036).

areas() gives the tags in the order of the document, the screen and the Postman collection. Each Area lists the Ops of
its routes; tests/test_apidocs.py fails when a route of the app has no Op, or an Op names a route that does not exist.
The texts of the operations are in English only (the labels of the screen are in English and French).
"""

from __future__ import annotations

from ..model import Area
from . import (
    access,
    account,
    admin,
    billing,
    companies,
    crm,
    crm_automation,
    crm_data,
    crm_insights,  # wave W2 task B
    finance,
    inventory,
    legal,
    powerware,
    production,
    quotes,  # wave W3 task A
    sales,
    trial,
)


def areas() -> list[Area]:
    """Every tag of the document, in order (built each time: the Ops are filled from their examples)."""
    return [
        *admin.areas(),
        *access.areas(),
        *companies.areas(),
        *billing.areas(),
        *account.areas(),
        *trial.areas(),
        *legal.areas(),
        *finance.areas(),
        *sales.areas(),
        *quotes.areas(),  # wave W3 task A
        *crm.areas(),
        *crm_data.areas(),
        *crm_insights.areas(),  # wave W2 task B
        *crm_automation.areas(),
        *inventory.areas(),
        *production.areas(),
        *powerware.areas(),
    ]
