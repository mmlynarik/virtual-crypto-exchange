"""Split coins into a catalogue (coin) and a price history (coin_price)

coin keeps only what a coin is; every price, the current one included, becomes a coin_price row, written by the
sync process. The stored coins are deleted: they were added by symbol and may include look-alike tokens.
Nothing references them yet, and the sync refills the catalogue from vce/coins/catalogue.py.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MARKET_COLUMNS = ("current_price", "market_cap", "circulating_supply", "total_supply")


def upgrade() -> None:
    op.execute("DELETE FROM coin")
    for column in MARKET_COLUMNS:
        op.drop_column("coin", column)
    op.drop_column("coin", "last_updated")
    op.add_column("coin", sa.Column("image_url", sa.String(length=512), nullable=True))
    op.alter_column(
        "coin",
        "max_supply",
        existing_type=sa.Float(),
        type_=sa.Numeric(precision=38, scale=18),
        postgresql_using="max_supply::numeric(38, 18)",
    )
    op.alter_column("coin", "name", existing_type=sa.String(length=256), nullable=False)
    op.alter_column("coin", "symbol", existing_type=sa.String(length=30), nullable=False)
    op.create_table(
        "coin_price",
        sa.Column("coin_id", sa.String(length=256), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price", sa.Numeric(precision=38, scale=18), nullable=False),
        sa.ForeignKeyConstraint(["coin_id"], ["coin.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("coin_id", "ts"),
    )


def downgrade() -> None:
    # The deleted coins and the dropped market data are not restored
    op.drop_table("coin_price")
    op.alter_column("coin", "symbol", existing_type=sa.String(length=30), nullable=True)
    op.alter_column("coin", "name", existing_type=sa.String(length=256), nullable=True)
    op.alter_column(
        "coin",
        "max_supply",
        existing_type=sa.Numeric(precision=38, scale=18),
        type_=sa.Float(),
        postgresql_using="max_supply::double precision",
    )
    op.drop_column("coin", "image_url")
    op.add_column("coin", sa.Column("last_updated", sa.DateTime(timezone=True), nullable=True))
    for column in MARKET_COLUMNS:
        op.add_column("coin", sa.Column(column, sa.Float(), nullable=True))
