"""Watchlist: each coin once, in order, with positions 0..n-1 after any change."""

import uuid

import pytest

from vce.watchlist.domain import Watchlist
from vce.watchlist.exceptions import WatchlistOrderMismatch

USER_ID = uuid.uuid7()


def watchlist(*coin_ids: str) -> Watchlist:
    return Watchlist.default(USER_ID, coin_ids)


def positions(watchlist: Watchlist) -> list[tuple[str, int]]:
    return [(item.coin_id, item.position) for item in watchlist.items]


def test_default_watches_the_coins_in_the_given_order():
    assert positions(watchlist("bitcoin", "ethereum")) == [("bitcoin", 0), ("ethereum", 1)]


def test_default_watches_a_repeated_coin_once():
    assert watchlist("bitcoin", "ethereum", "bitcoin").coin_ids == ["bitcoin", "ethereum"]


def test_add_watches_the_coin_at_the_end():
    wl = watchlist("bitcoin")

    wl.add("ethereum")

    assert positions(wl) == [("bitcoin", 0), ("ethereum", 1)]
    assert "ethereum" in wl


def test_add_of_a_watched_coin_keeps_its_place():
    wl = watchlist("bitcoin", "ethereum")

    wl.add("bitcoin")

    assert positions(wl) == [("bitcoin", 0), ("ethereum", 1)]


def test_remove_moves_the_coins_after_it_up_one_place():
    wl = watchlist("bitcoin", "ethereum", "solana")

    wl.remove("ethereum")

    assert positions(wl) == [("bitcoin", 0), ("solana", 1)]
    assert "ethereum" not in wl


def test_remove_of_an_unwatched_coin_changes_nothing():
    wl = watchlist("bitcoin", "ethereum")

    wl.remove("solana")

    assert positions(wl) == [("bitcoin", 0), ("ethereum", 1)]


def test_reorder_puts_the_coins_in_the_given_order():
    wl = watchlist("bitcoin", "ethereum", "solana")
    items = {item.coin_id: item for item in wl.items}

    wl.reorder(["solana", "bitcoin", "ethereum"])

    assert positions(wl) == [("solana", 0), ("bitcoin", 1), ("ethereum", 2)]
    # The same items, renumbered: SQLAlchemy updates their rows instead of deleting and inserting
    assert all(item is items[item.coin_id] for item in wl.items)


@pytest.mark.parametrize(
    "order",
    [
        ["solana", "bitcoin"],  # missing ethereum
        ["solana", "bitcoin", "ethereum", "dogecoin"],  # extra
        ["solana", "bitcoin", "bitcoin"],  # repeated, and missing ethereum
        ["solana", "bitcoin", "ethereum", "bitcoin"],  # repeated
    ],
)
def test_reorder_without_exactly_the_watched_coins_is_rejected_and_changes_nothing(order):
    wl = watchlist("bitcoin", "ethereum", "solana")

    with pytest.raises(WatchlistOrderMismatch):
        wl.reorder(order)

    assert positions(wl) == [("bitcoin", 0), ("ethereum", 1), ("solana", 2)]
