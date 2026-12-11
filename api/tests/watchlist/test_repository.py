"""WatchlistRepository and the watchlist tables, against the Postgres test database."""

import uuid

import pytest
from sqlalchemy import delete, func, select

from tests.fakes import GITHUB_ID
from vce.coins.domain import Coin
from vce.coins.orm import coin_table
from vce.uow import SqlAlchemyUnitOfWork
from vce.user.domain import User
from vce.user.orm import user_table
from vce.watchlist.domain import Watchlist
from vce.watchlist.orm import watchlist_item_table, watchlist_table

pytestmark = [pytest.mark.anyio, pytest.mark.db]

COIN_IDS = ("bitcoin", "ethereum", "solana")


async def add_user_and_coins(uow: SqlAlchemyUnitOfWork) -> User:
    user = User.from_github(github_id=GITHUB_ID, email="octo@example.com")
    async with uow:
        await uow.users.add(user)
        await uow.coins.upsert(
            [Coin(id=id, name=id.title(), symbol=id[:3], image_url=None, max_supply=None) for id in COIN_IDS]
        )
        await uow.commit()
    return user


async def add_watchlist(uow: SqlAlchemyUnitOfWork, *coin_ids: str) -> User:
    user = await add_user_and_coins(uow)
    async with uow:
        await uow.watchlists.add(Watchlist.default(user.id, coin_ids))
        await uow.commit()
    return user


async def stored_items(uow: SqlAlchemyUnitOfWork, user: User) -> list[tuple[str, int]]:
    """Straight from the table, ordered by position."""
    async with uow:
        result = await uow.session.execute(
            select(watchlist_item_table.c.coin_id, watchlist_item_table.c.position)
            .where(watchlist_item_table.c.user_id == user.id)
            .order_by(watchlist_item_table.c.position)
        )
        return [(row.coin_id, row.position) for row in result]


async def test_get_returns_the_stored_watchlist_with_its_items_in_order(uow: SqlAlchemyUnitOfWork):
    user = await add_watchlist(uow, "solana", "bitcoin", "ethereum")

    async with uow:
        watchlist = await uow.watchlists.get(user.id)

    assert watchlist is not None
    assert watchlist.user_id == user.id
    # Loaded with the watchlist, so readable after the block
    assert [(item.coin_id, item.position) for item in watchlist.items] == [
        ("solana", 0),
        ("bitcoin", 1),
        ("ethereum", 2),
    ]
    assert all(item.created_at is not None for item in watchlist.items)


async def test_get_of_a_user_without_a_watchlist_is_none(uow: SqlAlchemyUnitOfWork):
    async with uow:
        assert await uow.watchlists.get(uuid.uuid7()) is None


async def test_add_remove_and_reorder_persist_through_the_items(uow: SqlAlchemyUnitOfWork):
    user = await add_watchlist(uow, "bitcoin", "ethereum")

    async with uow:
        watchlist = await uow.watchlists.lock(user.id)
        assert watchlist is not None
        watchlist.add("solana")
        await uow.commit()
    assert await stored_items(uow, user) == [("bitcoin", 0), ("ethereum", 1), ("solana", 2)]

    async with uow:
        watchlist = await uow.watchlists.lock(user.id)
        assert watchlist is not None
        watchlist.remove("bitcoin")
        await uow.commit()
    assert await stored_items(uow, user) == [("ethereum", 0), ("solana", 1)]

    async with uow:
        watchlist = await uow.watchlists.lock(user.id)
        assert watchlist is not None
        watchlist.reorder(["solana", "ethereum"])
        await uow.commit()
    assert await stored_items(uow, user) == [("solana", 0), ("ethereum", 1)]


async def test_a_coin_removed_and_added_back_in_one_commit_is_stored_once(uow: SqlAlchemyUnitOfWork):
    user = await add_watchlist(uow, "bitcoin", "ethereum")

    async with uow:
        watchlist = await uow.watchlists.lock(user.id)
        assert watchlist is not None
        watchlist.remove("bitcoin")
        watchlist.add("bitcoin")
        await uow.commit()

    assert await stored_items(uow, user) == [("ethereum", 0), ("bitcoin", 1)]
    async with uow:
        watchlist = await uow.watchlists.get(user.id)
    assert watchlist is not None and all(item.created_at is not None for item in watchlist.items)


async def test_lock_returns_none_for_a_user_without_a_watchlist(uow: SqlAlchemyUnitOfWork):
    async with uow:
        assert await uow.watchlists.lock(uuid.uuid7()) is None


async def test_deleting_a_user_deletes_their_watchlist(uow: SqlAlchemyUnitOfWork):
    user = await add_watchlist(uow, "bitcoin", "ethereum")

    async with uow:
        await uow.session.execute(delete(user_table).where(user_table.c.id == user.id))
        await uow.commit()

    async with uow:
        assert await uow.watchlists.get(user.id) is None
        assert await uow.session.scalar(select(func.count()).select_from(watchlist_item_table)) == 0


async def test_deleting_a_coin_removes_it_from_watchlists(uow: SqlAlchemyUnitOfWork):
    user = await add_watchlist(uow, "bitcoin", "ethereum")

    async with uow:
        await uow.session.execute(delete(coin_table).where(coin_table.c.id == "bitcoin"))
        await uow.commit()

    # The row goes; the remaining positions keep their gap until the watchlist is next changed
    assert await stored_items(uow, user) == [("ethereum", 1)]
    async with uow:
        assert await uow.session.scalar(select(func.count()).select_from(watchlist_table)) == 1
