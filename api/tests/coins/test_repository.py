"""CoinRepository and CoinPriceRepository, against the Postgres test database."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from vce.coins.domain import Coin, CoinPrice
from vce.coins.orm import coin_price_table
from vce.uow import SqlAlchemyUnitOfWork

pytestmark = [pytest.mark.anyio, pytest.mark.db]

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


def coin(id: str, name: str | None = None, image_url: str | None = None) -> Coin:
    return Coin(
        id=id, name=name or id.title(), symbol=id[:3], image_url=image_url, max_supply=Decimal(21000000)
    )


def price(coin_id: str, minutes: int, value: str) -> CoinPrice:
    return CoinPrice(coin_id=coin_id, ts=T0 + timedelta(minutes=minutes), price=Decimal(value))


async def add_coins(uow: SqlAlchemyUnitOfWork, *ids: str) -> None:
    async with uow:
        await uow.coins.upsert([coin(id) for id in ids])
        await uow.commit()


async def add_prices(uow: SqlAlchemyUnitOfWork, *prices: CoinPrice) -> None:
    async with uow:
        await uow.coin_prices.add(prices)
        await uow.commit()


async def stored_prices(uow: SqlAlchemyUnitOfWork) -> list[tuple[str, datetime, Decimal]]:
    async with uow:
        result = await uow.session.execute(
            select(coin_price_table).order_by(coin_price_table.c.coin_id, coin_price_table.c.ts)
        )
        return [(row.coin_id, row.ts, row.price) for row in result]


async def test_upsert_inserts_new_coins(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "bitcoin", "ethereum")

    async with uow:
        bitcoin = await uow.coins.get_by_id("bitcoin")
        assert [c.id for c in await uow.coins.list()] == ["bitcoin", "ethereum"]

    assert bitcoin is not None
    assert (bitcoin.name, bitcoin.symbol, bitcoin.max_supply) == ("Bitcoin", "bit", Decimal(21000000))


async def test_upsert_updates_the_catalogue_fields_of_a_stored_coin(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "bitcoin")

    async with uow:
        await uow.coins.upsert([coin("bitcoin", name="Bitcoin (BTC)", image_url="https://img.test/new.png")])
        await uow.commit()
    async with uow:
        bitcoin = await uow.coins.get_by_id("bitcoin")

    assert bitcoin is not None
    assert (bitcoin.name, bitcoin.image_url) == ("Bitcoin (BTC)", "https://img.test/new.png")


async def test_list_sorts_by_name(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "solana", "bitcoin", "ethereum")

    async with uow:
        assert [c.id for c in await uow.coins.list()] == ["bitcoin", "ethereum", "solana"]


async def test_existing_ids_keeps_the_given_order_and_drops_unknown_ids(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "bitcoin", "ethereum")

    async with uow:
        assert await uow.coins.existing_ids(["ethereum", "bitcon", "bitcoin"]) == ["ethereum", "bitcoin"]


async def test_add_skips_a_price_already_stored_for_the_same_time(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "bitcoin")
    await add_prices(uow, price("bitcoin", 0, "95000"))

    await add_prices(uow, price("bitcoin", 0, "96000"), price("bitcoin", 5, "97000"))

    assert await stored_prices(uow) == [
        ("bitcoin", T0, Decimal(95000)),
        ("bitcoin", T0 + timedelta(minutes=5), Decimal(97000)),
    ]


async def test_latest_returns_the_newest_price_per_coin(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "bitcoin", "ethereum")
    await add_prices(
        uow, price("bitcoin", 0, "95000"), price("bitcoin", 5, "96000"), price("ethereum", 0, "3500")
    )

    async with uow:
        latest = await uow.coin_prices.latest(["bitcoin", "ethereum"])

    assert {id: (p.ts, p.price) for id, p in latest.items()} == {
        "bitcoin": (T0 + timedelta(minutes=5), Decimal(96000)),
        "ethereum": (T0, Decimal(3500)),
    }


async def test_latest_at_returns_the_newest_price_at_or_before_that_time(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "bitcoin")
    await add_prices(
        uow, price("bitcoin", 0, "95000"), price("bitcoin", 5, "96000"), price("bitcoin", 10, "97000")
    )

    async with uow:
        at_5 = await uow.coin_prices.latest(["bitcoin"], at=T0 + timedelta(minutes=5))
        at_7 = await uow.coin_prices.latest(["bitcoin"], at=T0 + timedelta(minutes=7))
        before_any = await uow.coin_prices.latest(["bitcoin"], at=T0 - timedelta(minutes=1))

    assert at_5["bitcoin"].price == Decimal(96000)
    assert at_7["bitcoin"].price == Decimal(96000)
    assert before_any == {}


async def test_latest_leaves_out_a_coin_without_a_price(uow: SqlAlchemyUnitOfWork):
    await add_coins(uow, "bitcoin", "ethereum")
    await add_prices(uow, price("bitcoin", 0, "95000"))

    async with uow:
        latest = await uow.coin_prices.latest(["bitcoin", "ethereum", "bitcon"])

    assert set(latest) == {"bitcoin"}


async def test_an_older_price_added_later_does_not_become_the_latest(uow: SqlAlchemyUnitOfWork):
    """A slow or repeated sync run can only add history: the newest sample stays the current price."""
    await add_coins(uow, "bitcoin")
    await add_prices(uow, price("bitcoin", 10, "97000"))

    await add_prices(uow, price("bitcoin", 0, "95000"))
    async with uow:
        latest = await uow.coin_prices.latest(["bitcoin"])

    assert latest["bitcoin"].price == Decimal(97000)


async def test_latest_of_no_coins_is_empty(uow: SqlAlchemyUnitOfWork):
    async with uow:
        assert await uow.coin_prices.latest([]) == {}


# The design's worked example: Bitcoin samples at 09:52, 10:01 and 10:06, one Ethereum sample at 10:02
GRID = [T0 - timedelta(minutes=5), T0, T0 + timedelta(minutes=5), T0 + timedelta(minutes=7, seconds=30)]


async def add_worked_example(uow: SqlAlchemyUnitOfWork) -> None:
    await add_coins(uow, "bitcoin", "ethereum")
    await add_prices(
        uow,
        price("bitcoin", -8, "100"),
        price("bitcoin", 1, "101"),
        price("bitcoin", 6, "102"),
        price("ethereum", 2, "50"),
    )


async def read_series(uow: SqlAlchemyUnitOfWork) -> dict[str, list[tuple[datetime, Decimal]]]:
    async with uow:
        series = await uow.coin_prices.series(["bitcoin", "ethereum"], GRID)
    return {id: [(p.ts, p.price) for p in prices] for id, prices in series.items()}


async def test_series_returns_each_coins_price_as_of_each_grid_point(uow: SqlAlchemyUnitOfWork):
    await add_worked_example(uow)

    series = await read_series(uow)

    # Each ts is the grid point, not the sample's own time
    assert series == {
        "bitcoin": [
            (GRID[0], Decimal(100)),
            (GRID[1], Decimal(100)),
            (GRID[2], Decimal(101)),
            (GRID[3], Decimal(102)),
        ],
        "ethereum": [(GRID[2], Decimal(50)), (GRID[3], Decimal(50))],
    }


async def test_series_carries_the_previous_price_over_a_step_without_a_sample(uow: SqlAlchemyUnitOfWork):
    await add_worked_example(uow)

    series = await read_series(uow)

    # No Bitcoin sample between 09:55 and 10:00
    assert series["bitcoin"][1] == (T0, Decimal(100))


async def test_series_first_point_uses_a_sample_from_before_the_grid(uow: SqlAlchemyUnitOfWork):
    await add_worked_example(uow)

    series = await read_series(uow)

    # The 09:52 sample is before the grid's first point, 09:55
    assert series["bitcoin"][0] == (GRID[0], Decimal(100))


async def test_series_leaves_out_points_before_a_coins_first_sample(uow: SqlAlchemyUnitOfWork):
    await add_worked_example(uow)

    series = await read_series(uow)

    assert [ts for ts, _ in series["ethereum"]] == GRID[2:]


async def test_series_last_point_equals_latest(uow: SqlAlchemyUnitOfWork):
    await add_worked_example(uow)

    series = await read_series(uow)
    async with uow:
        latest = await uow.coin_prices.latest(["bitcoin", "ethereum"], at=GRID[-1])

    assert {id: prices[-1][1] for id, prices in series.items()} == {id: p.price for id, p in latest.items()}


async def test_series_leaves_out_a_coin_without_prices_and_answers_empty_input(uow: SqlAlchemyUnitOfWork):
    await add_worked_example(uow)

    async with uow:
        assert set(await uow.coin_prices.series(["bitcoin", "dogecoin"], GRID)) == {"bitcoin"}
        assert await uow.coin_prices.series([], GRID) == {}
        assert await uow.coin_prices.series(["bitcoin"], []) == {}
