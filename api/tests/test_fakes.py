"""FakeUnitOfWork keeps the AbstractUnitOfWork rules, so service tests catch a missing commit."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tests.fakes import USER_ID, FakeUnitOfWork, password_user
from vce.coins.domain import CoinPrice
from vce.uow import UniqueViolation
from vce.watchlist.domain import Watchlist


def test_uncommitted_add_is_rolled_back_when_the_block_ends():
    uow = FakeUnitOfWork()

    async def main():
        async with uow:
            await uow.users.add(password_user())

    asyncio.run(main())
    assert uow.users.users == []


def test_uncommitted_change_is_rolled_back_on_the_same_object():
    user = password_user()
    uow = FakeUnitOfWork()
    uow.users.users.append(user)

    async def main():
        async with uow:
            user.link_github(7)

    asyncio.run(main())
    assert uow.users.users == [user]
    assert user.github_id is None


def test_rollback_on_exception():
    user = password_user()
    uow = FakeUnitOfWork()
    uow.users.users.append(user)

    async def main():
        async with uow:
            user.link_github(7)
            raise RuntimeError

    with pytest.raises(RuntimeError):
        asyncio.run(main())
    assert user.github_id is None


def test_committed_changes_survive_a_later_rollback():
    user = password_user()
    uow = FakeUnitOfWork()

    async def main():
        async with uow:
            await uow.users.add(user)
            await uow.commit()
            user.link_github(7)

    asyncio.run(main())
    assert uow.users.users == [user]
    assert user.github_id is None
    assert uow.commits == 1


def test_failing_commit_rolls_back_then_applies_the_concurrent_write():
    winner = password_user(github_id=7)
    uow = FakeUnitOfWork(failing_commits=1, concurrent_write=lambda: uow.users.users.append(winner))

    async def main():
        async with uow:
            await uow.users.add(password_user())
            with pytest.raises(UniqueViolation):
                await uow.commit()
            assert uow.users.users == [winner]

    asyncio.run(main())
    # The concurrent request's write was committed, so this block's rollback keeps it
    assert uow.users.users == [winner]
    assert uow.commits == 0


def test_concurrent_commit_survives_the_blocks_rollback():
    user = password_user()
    uow = FakeUnitOfWork()
    uow.users.users.append(user)

    async def main():
        async with uow:
            uow.commit_concurrent_write(lambda: user.link_github(99))

    asyncio.run(main())
    assert user.github_id == 99


def test_fake_price_series_matches_the_repository():
    t0 = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    uow = FakeUnitOfWork()
    asyncio.run(
        uow.coin_prices.add(
            [
                CoinPrice(coin_id="bitcoin", ts=t0 - timedelta(minutes=8), price=Decimal(100)),
                CoinPrice(coin_id="bitcoin", ts=t0 + timedelta(minutes=1), price=Decimal(101)),
                CoinPrice(coin_id="ethereum", ts=t0 + timedelta(minutes=2), price=Decimal(50)),
            ]
        )
    )
    grid = [t0 - timedelta(minutes=5), t0, t0 + timedelta(minutes=5)]

    series = asyncio.run(uow.coin_prices.series(["bitcoin", "ethereum", "dogecoin"], grid))

    assert {id: [(p.ts, p.price) for p in prices] for id, prices in series.items()} == {
        "bitcoin": [(grid[0], Decimal(100)), (grid[1], Decimal(100)), (grid[2], Decimal(101))],
        "ethereum": [(grid[2], Decimal(50))],
    }


@pytest.mark.parametrize(
    "change",
    [
        lambda wl: wl.add("solana"),  # appends to the items list in place
        lambda wl: wl.remove("bitcoin"),  # replaces the list, and renumbers the item left
        lambda wl: wl.reorder(["ethereum", "bitcoin"]),  # renumbers the items
    ],
)
def test_uncommitted_watchlist_change_is_rolled_back(change):
    watchlist = Watchlist.default(USER_ID, ["bitcoin", "ethereum"])
    uow = FakeUnitOfWork()
    uow.watchlists.watchlists[USER_ID] = watchlist

    async def main():
        async with uow:
            change(await uow.watchlists.lock(USER_ID))

    asyncio.run(main())
    assert uow.watchlists.watchlists[USER_ID] is watchlist
    assert [(item.coin_id, item.position) for item in watchlist.items] == [("bitcoin", 0), ("ethereum", 1)]
