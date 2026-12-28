"""Stock balances (phase R3): on hand and reserved quantity per product, warehouse, location, lot and serial.

Updated in the same transaction as each movement (stock_movements is the ledger, this table its running total),
so reading the stock no longer replays every movement. The texts keep the spelling of the first movement;
the key ignores case, like everywhere else in the ERP.
"""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Sequence,
    Table,
    Text,
    func,
)

from ..database import Base
from .master import SPECS, ci_column

stock_balances = Table(
    "stock_balances",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("product", Text, nullable=False),
    Column("warehouse", Text, nullable=False),
    Column("location", Text, nullable=False, server_default=""),
    Column("lot", Text, nullable=False, server_default=""),
    Column("serial", Text, nullable=False, server_default=""),
    Column("qty", Numeric, nullable=False, server_default="0"),
    Column("reserved", Numeric, nullable=False, server_default="0"),
    Column("expiry", Date, nullable=True),
    # the key ignoring case, on generated lower() columns (row-level security, docs/decisions/0038 §2)
    *(ci_column(c) for c in ("product", "warehouse", "location", "lot", "serial")),
    Index(
        "uq_stock_balances_key",
        "company_id",
        "product_ci",
        "warehouse_ci",
        "location_ci",
        "lot_ci",
        "serial_ci",
        unique=True,
    ),
)

# Why the stock value changed by something else than the value of its movements (docs/decisions/0048, migration 0070):
# written once by the StockService, never changed. amount = stock_change - movement_value, so for each product the
# change of the stock value is the sum of the movement values plus the sum of these amounts.
VARIANCE_KINDS = ("standard_price", "negative_stock", "standard_change", "method_change")
stock_value_variances = Table(
    "stock_value_variances",
    Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("company_id", BigInteger, ForeignKey("companies.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("day", Date, nullable=False),  # the date of the movement, or the day the product was changed
    Column("product", Text, nullable=False),
    Column("cost_method", Text, nullable=False),
    Column("movement_no", BigInteger, nullable=True),  # NULL: a change of the product, no movement
    Column("doc_type", Text, nullable=False, server_default=""),
    Column("doc_no", Text, nullable=False, server_default=""),
    Column("warehouse", Text, nullable=False, server_default=""),
    Column("qty", Numeric, nullable=False),  # received; on hand for a change of the product
    Column("unit_cost", Numeric, nullable=False),  # booked by the movement; before the change of the product
    Column("stock_unit_cost", Numeric, nullable=False),  # what values the stock after it
    Column("movement_value", Numeric, nullable=False),
    Column("stock_change", Numeric, nullable=False),
    Column("amount", Numeric, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    ci_column("product"),
    CheckConstraint(
        "kind IN ('standard_price', 'negative_stock', 'standard_change', 'method_change')",
        name="ck_stock_value_variances_kind",
    ),
    CheckConstraint("amount = stock_change - movement_value", name="ck_stock_value_variances_amount"),
    Index("ix_stock_value_variances_day", "company_id", "day"),
    Index("ix_stock_value_variances_product", "company_id", "product_ci", "day"),
)

# The ledger is read by product, by document and by lot (powererp.modules.inventory.ledger), never whole: migration 0035
_movements = SPECS["stock_movements"].table
# by product and lot ignoring case: on generated <col>_ci columns (row-level security, docs/decisions/0038 §2)
_movements.append_column(ci_column("product"))
_movements.append_column(ci_column("lot"))
Index("ix_stock_movements_product", _movements.c.company_id, _movements.c.product_ci)
Index("ix_stock_movements_document", _movements.c.company_id, _movements.c.doc_type, _movements.c.doc_no)
Index("ix_stock_movements_lot", _movements.c.company_id, _movements.c.lot_ci)
# The movement numbers (iNo): nextval of this sequence, no row lock (powererp.stock.next_movement_no)
stock_movement_no_seq = Sequence("stock_movement_no_seq", metadata=Base.metadata)
