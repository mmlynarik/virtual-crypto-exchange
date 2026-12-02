from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import DateTime, String, func, literal, select, true
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from vce.coins.domain import Coin, CoinPrice
from vce.coins.orm import coin_price_table, coin_table

# What an upsert overwrites on a stored coin
CATALOGUE_FIELDS = ("name", "symbol", "image_url", "max_supply")


class CoinRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, id: str) -> Coin | None:
        return await self.session.get(Coin, id)

    async def upsert(self, coins: Sequence[Coin]) -> None:
        """Insert new coins, and update the catalogue fields of stored ones. Core, not session.add: an ORM add
        would fail the whole transaction on the first stored coin instead of updating it."""
        if not coins:
            return
        stmt = insert(coin_table)
        stmt = stmt.on_conflict_do_update(
            index_elements=["id"], set_={field: stmt.excluded[field] for field in CATALOGUE_FIELDS}
        )
        await self.session.execute(
            stmt, [{"id": c.id, **{field: getattr(c, field) for field in CATALOGUE_FIELDS}} for c in coins]
        )

    async def existing_ids(self, ids: Iterable[str]) -> list[str]:
        """Which of these ids are in the catalogue, in the given order."""
        ids = [*ids]
        result = await self.session.execute(select(coin_table.c.id).where(coin_table.c.id.in_(ids)))
        stored = set(result.scalars())
        return [id for id in ids if id in stored]

    # Last: after it, `list` in this class's annotations would mean this method, not the builtin
    async def list(self) -> list[Coin]:
        result = await self.session.execute(select(Coin).order_by(coin_table.c.name))
        return list(result.scalars().all())


class CoinPriceRepository:
    """Every price read goes through here. Each query reads one coin at a time from the (coin_id, ts) primary
    key, so it stays fast however long the history grows. Never read the newest prices with DISTINCT ON
    (coin_id): Postgres can't skip through the index to the next coin, so it would read the whole history
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, prices: Sequence[CoinPrice]) -> None:
        """Insert the prices. One already stored for the same coin and time is skipped. Core, not session.add:
        an ORM add would fail the whole transaction on the first duplicate instead of skipping it."""
        if not prices:
            return
        stmt = insert(coin_price_table).on_conflict_do_nothing(index_elements=["coin_id", "ts"])
        await self.session.execute(
            stmt, [{"coin_id": p.coin_id, "ts": p.ts, "price": p.price} for p in prices]
        )

    async def latest(self, coin_ids: Sequence[str], at: datetime | None = None) -> dict[str, CoinPrice]:
        """The newest price per coin, or the newest at or before `at`. A coin with none, or not in the
        catalogue, is left out. One LATERAL primary-key lookup per coin."""
        if not coin_ids:
            return {}
        newest = select(coin_price_table).where(coin_price_table.c.coin_id == coin_table.c.id)
        if at is not None:
            newest = newest.where(coin_price_table.c.ts <= at)
        newest_lateral = newest.order_by(coin_price_table.c.ts.desc()).limit(1).lateral("newest")
        price = aliased(CoinPrice, newest_lateral)
        stmt = (
            select(price)
            .select_from(coin_table)
            .join(newest_lateral, true())
            .where(coin_table.c.id.in_(coin_ids))
        )
        result = await self.session.execute(stmt)
        return {p.coin_id: p for p in result.scalars()}

    async def series(self, coin_ids: Sequence[str], grid: Sequence[datetime]) -> dict[str, list[CoinPrice]]:
        """Each coin's price as of each grid point: its newest price at or before the point, in grid order. A
        point before the coin's first price is left out, and so is a coin with none. The returned
        CoinPrice.ts is the grid point, not the price's own time. Both lists travel as one array parameter
        each, and a LATERAL primary-key lookup runs per coin and point."""
        if not coin_ids or not grid:
            return {}
        coin = (
            func.unnest(literal(list(coin_ids), ARRAY(String))).table_valued("id").render_derived(name="coin")
        )
        point = (
            func.unnest(literal(list(grid), ARRAY(DateTime(timezone=True))))
            .table_valued("t")
            .render_derived(name="point")
        )
        as_of = (
            select(coin_price_table.c.price)
            .where(coin_price_table.c.coin_id == coin.c.id, coin_price_table.c.ts <= point.c.t)
            .order_by(coin_price_table.c.ts.desc())
            .limit(1)
            .lateral("as_of")
        )
        stmt = (
            select(coin.c.id.label("coin_id"), point.c.t.label("ts"), as_of.c.price)
            .select_from(coin.join(point, true()).join(as_of, true()))
            .order_by(coin.c.id, point.c.t)
        )
        # Built here, not loaded as mapped rows: each ts is a grid point, and nothing writes these back
        prices: dict[str, list[CoinPrice]] = defaultdict(list)
        for row in await self.session.execute(stmt):
            prices[row.coin_id].append(CoinPrice(coin_id=row.coin_id, ts=row.ts, price=row.price))
        return dict(prices)
