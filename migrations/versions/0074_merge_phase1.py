"""Phase 1: one head again for the parallel migrations (no change of the database).

Revision ID: 0074
Revises: 0069, 0070, 0071, 0073
"""

from __future__ import annotations

revision = "0074"
down_revision = ("0069", "0070", "0071", "0073")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
