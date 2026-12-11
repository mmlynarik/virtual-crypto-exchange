from typing import Any
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from vce.watchlist.domain import Watchlist
from vce.watchlist.orm import watchlist_table


class WatchlistRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, watchlist: Watchlist) -> None:
        self.session.add(watchlist)

    async def get(self, user_id: UUID) -> Watchlist | None:
        """The user's watchlist with its items, for reading."""
        result = await self.session.execute(self._with_items(user_id))
        return result.scalars().one_or_none()

    async def lock(self, user_id: UUID) -> Watchlist | None:
        """The user's watchlist with its items, for changing: its row stays locked (SELECT ... FOR UPDATE) until
        the transaction ends, so two edits of the same watchlist, e.g. from two browser tabs, run one after
        the other. The items are read after the lock, and replace any already loaded in the session."""
        stmt = self._with_items(user_id).with_for_update().execution_options(populate_existing=True)
        result = await self.session.execute(stmt)
        return result.scalars().one_or_none()

    @staticmethod
    def _with_items(user_id: UUID) -> Select[Any]:
        # items is lazy="raise", so it's loaded here explicitly, with a second SELECT
        return (
            select(Watchlist)
            .where(watchlist_table.c.user_id == user_id)
            .options(selectinload(Watchlist.items))  # type: ignore[misc, arg-type]
        )
