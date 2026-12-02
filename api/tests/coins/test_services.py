"""The coin services, with CoinGecko faked over HTTP."""

import asyncio
import logging
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from tests.fakes import FakeUnitOfWork, coingecko_client, market_item
from vce.coins import services
from vce.coins.catalogue import CATALOGUE_COIN_IDS
from vce.coins.domain import Coin
from vce.coins.exceptions import CoinNotFound


def stored_coin(id: str, name: str | None = None) -> Coin:
    return Coin(id=id, name=name or id.title(), symbol=id[:3], image_url=None, max_supply=None)


def test_catalogue_lists_coingecko_ids_once_and_no_stablecoins():
    assert len(CATALOGUE_COIN_IDS) == 20
    assert len(set(CATALOGUE_COIN_IDS)) == len(CATALOGUE_COIN_IDS)
    assert not {"tether", "usd-coin", "dai"} & set(CATALOGUE_COIN_IDS)


def test_sync_stores_every_listed_coin_and_its_price():
    markets = {
        "bitcoin": market_item("bitcoin", price=95000.5),
        "ethereum": market_item("ethereum", price=3500),
    }
    uow = FakeUnitOfWork()

    asyncio.run(services.sync_coins(uow, coingecko_client(markets), coin_ids=["bitcoin", "ethereum"]))

    assert set(uow.coins.coins) == {"bitcoin", "ethereum"}
    prices = {(p.coin_id, p.price) for p in uow.coin_prices.prices.values()}
    assert prices == {("bitcoin", Decimal("95000.5")), ("ethereum", Decimal(3500))}
    assert uow.commits == 1


@pytest.mark.parametrize("missing", ["current_price", "last_updated"])
def test_sync_lists_a_coin_without_a_price_or_time_but_stores_no_price_for_it(missing):
    item = market_item("bitcoin")
    item[missing] = None
    markets = {"bitcoin": item}
    uow = FakeUnitOfWork()

    asyncio.run(services.sync_coins(uow, coingecko_client(markets), coin_ids=["bitcoin"]))

    assert set(uow.coins.coins) == {"bitcoin"}
    assert uow.coin_prices.prices == {}


def test_sync_without_a_coingecko_update_adds_no_price():
    markets = {"bitcoin": market_item("bitcoin", price=95000)}
    uow = FakeUnitOfWork()
    client = coingecko_client(markets)

    asyncio.run(services.sync_coins(uow, client, coin_ids=["bitcoin"]))
    markets["bitcoin"]["current_price"] = 96000  # a new price, but CoinGecko's last_updated didn't change
    asyncio.run(services.sync_coins(uow, client, coin_ids=["bitcoin"]))

    assert [p.price for p in uow.coin_prices.prices.values()] == [Decimal(95000)]


def test_sync_appends_a_newer_price():
    markets = {"bitcoin": market_item("bitcoin", price=95000, last_updated="2026-11-29T10:00:00Z")}
    uow = FakeUnitOfWork()
    client = coingecko_client(markets)

    asyncio.run(services.sync_coins(uow, client, coin_ids=["bitcoin"]))
    markets["bitcoin"] = market_item("bitcoin", price=96000, last_updated="2026-11-29T10:05:00Z")
    asyncio.run(services.sync_coins(uow, client, coin_ids=["bitcoin"]))

    latest = asyncio.run(uow.coin_prices.latest(["bitcoin"]))
    assert len(uow.coin_prices.prices) == 2
    assert (latest["bitcoin"].price, latest["bitcoin"].ts) == (
        Decimal(96000),
        datetime(2026, 11, 29, 10, 5, tzinfo=UTC),
    )


def test_sync_updates_a_stored_coin_whose_catalogue_fields_changed():
    markets = {"bitcoin": market_item("bitcoin", name="Bitcoin", image="https://img.test/old.png")}
    uow = FakeUnitOfWork()
    client = coingecko_client(markets)

    asyncio.run(services.sync_coins(uow, client, coin_ids=["bitcoin"]))
    markets["bitcoin"] = market_item("bitcoin", name="Bitcoin (BTC)", image="https://img.test/new.png")
    asyncio.run(services.sync_coins(uow, client, coin_ids=["bitcoin"]))

    coin = uow.coins.coins["bitcoin"]
    assert (coin.name, coin.image_url) == ("Bitcoin (BTC)", "https://img.test/new.png")


def test_sync_logs_and_skips_an_id_coingecko_does_not_know(caplog):
    markets = {"bitcoin": market_item("bitcoin")}
    uow = FakeUnitOfWork()

    with caplog.at_level(logging.WARNING, logger="vce.coins.services"):
        asyncio.run(services.sync_coins(uow, coingecko_client(markets), coin_ids=["bitcoin", "bitcon"]))

    assert set(uow.coins.coins) == {"bitcoin"}
    assert "bitcon" in caplog.text


def test_sync_stores_nothing_when_coingecko_fails():
    uow = FakeUnitOfWork()
    client = coingecko_client({"bitcoin": market_item("bitcoin")}, status_code=429)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(services.sync_coins(uow, client, coin_ids=["bitcoin"]))

    assert (uow.coins.coins, uow.coin_prices.prices, uow.commits) == ({}, {}, 0)


def test_get_catalogue_returns_the_stored_coins_by_name():
    uow = FakeUnitOfWork()
    uow.coins.coins = {
        c.id: c for c in [stored_coin("solana"), stored_coin("bitcoin"), stored_coin("ethereum")]
    }

    coins = asyncio.run(services.get_catalogue(uow))

    assert [c.id for c in coins] == ["bitcoin", "ethereum", "solana"]


def test_get_coin_returns_the_stored_coin():
    uow = FakeUnitOfWork()
    uow.coins.coins = {"bitcoin": stored_coin("bitcoin")}

    assert asyncio.run(services.get_coin("bitcoin", uow)).id == "bitcoin"


def test_get_coin_of_an_unknown_id_rejected():
    with pytest.raises(CoinNotFound):
        asyncio.run(services.get_coin("bitcon", FakeUnitOfWork()))
