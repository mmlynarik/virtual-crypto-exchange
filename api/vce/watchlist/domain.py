from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Self
from uuid import UUID

from vce.watchlist.exceptions import WatchlistOrderMismatch


class WatchlistItem:
    """One watched coin. No user_id: the Watchlist.items relationship fills it in on flush, so it can't
    disagree with its watchlist."""

    def __init__(self, coin_id: str, position: int, created_at: datetime | None = None):
        self.coin_id = coin_id
        self.position = position
        # Set here, not left to the server default: a coin removed and added back in one flush is stored as an
        # UPDATE of its old row, which would write None
        self.created_at = created_at or datetime.now(UTC)

    def __repr__(self) -> str:
        return f"WatchlistItem(coin_id={self.coin_id!r}, position={self.position!r})"


class Watchlist:
    """A user's watched coins in display order. Each coin appears once, and positions are always 0..n-1 in
    list order. SQLAlchemy stores what changes in items: added, removed (delete-orphan) and renumbered."""

    def __init__(self, user_id: UUID, items: list[WatchlistItem] | None = None):
        self.user_id = user_id
        self.items = items if items is not None else []

    @classmethod
    def default(cls, user_id: UUID, coin_ids: Iterable[str]) -> Self:
        """The watchlist a new user starts with."""
        watchlist = cls(user_id)
        for coin_id in coin_ids:
            watchlist.add(coin_id)
        return watchlist

    @property
    def coin_ids(self) -> list[str]:
        return [item.coin_id for item in self.items]

    def __contains__(self, coin_id: str) -> bool:
        return coin_id in self.coin_ids

    def add(self, coin_id: str) -> None:
        """Watch the coin, at the end. A coin already watched keeps its place."""
        if coin_id not in self:
            self.items.append(WatchlistItem(coin_id, position=len(self.items)))

    def remove(self, coin_id: str) -> None:
        """Stop watching the coin, if it's watched. The coins after it move up one place."""
        self.items = [item for item in self.items if item.coin_id != coin_id]  # delete-orphan deletes the row
        self._renumber()

    def reorder(self, coin_ids: list[str]) -> None:
        """Put the coins in this order. Raises WatchlistOrderMismatch unless coin_ids lists exactly the watched
        coins, each once: a client working from a stale list must reload rather than silently add or drop
        coins."""
        if sorted(coin_ids) != sorted(self.coin_ids):
            raise WatchlistOrderMismatch
        by_coin_id = {item.coin_id: item for item in self.items}
        self.items = [by_coin_id[coin_id] for coin_id in coin_ids]
        self._renumber()

    def _renumber(self) -> None:
        for position, item in enumerate(self.items):
            item.position = position

    def __repr__(self) -> str:
        return f"Watchlist(user_id={self.user_id!r}, coin_ids={self.coin_ids!r})"
