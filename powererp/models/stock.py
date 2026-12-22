"""Stock balances (phase R3): on hand and reserved quantity per product, warehouse, location, lot and serial.

Updated in the same transaction as each movement (stock_movements is the ledger, this table its running total),
so reading the stock no longer replays every movement. The texts keep the spelling of the first movement;
the key ignores case, like everywhere else in the ERP.
"""

from sqlalchemy import BigInteger, Column, Date, ForeignKey, Index, Numeric, Sequence, Table, Text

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
