from sqlalchemy import UUID, Column, DateTime, ForeignKey, Integer, String, Table, func

from vce.db import metadata

watchlist_table = Table(
    "watchlist",
    metadata,
    Column("user_id", UUID, ForeignKey("user.id", ondelete="CASCADE"), primary_key=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

watchlist_item_table = Table(
    "watchlist_item",
    metadata,
    Column("user_id", UUID, ForeignKey("watchlist.user_id", ondelete="CASCADE"), primary_key=True),
    Column("coin_id", String(256), ForeignKey("coin.id", ondelete="CASCADE"), primary_key=True),
    Column("position", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
