"""Add the watchlist: one watchlist row per user, and its items in display order

watchlist has no data of its own: it's the parent the items are mapped through, and the row that edits lock.
No user gets a watchlist here; sign-up creates the default one from step 6 on.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-02

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "watchlist",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "watchlist_item",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("coin_id", sa.String(length=256), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["watchlist.user_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["coin_id"], ["coin.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "coin_id"),
    )


def downgrade() -> None:
    op.drop_table("watchlist_item")
    op.drop_table("watchlist")
