from sqlalchemy import Column, DateTime, ForeignKey, Numeric, String, Table

from vce.db import metadata
from vce.settings import COIN_DECIMALS, COIN_PRECISION

coin_table = Table(
    "coin",
    metadata,
    Column("id", String(256), primary_key=True),
    Column("name", String(256), nullable=False),
    Column("symbol", String(30), nullable=False),
    Column("image_url", String(512)),
    Column("max_supply", Numeric(COIN_PRECISION, COIN_DECIMALS)),
)

coin_price_table = Table(
    "coin_price",
    metadata,
    Column("coin_id", String(256), ForeignKey("coin.id", ondelete="CASCADE"), primary_key=True),
    Column("ts", DateTime(timezone=True), primary_key=True),
    Column("price", Numeric(COIN_PRECISION, COIN_DECIMALS), nullable=False),
)
