"""get_markets, against a fake CoinGecko /coins/markets."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from tests.fakes import coingecko_client, market_item
from vce.coins.coingecko import API_KEY_HEADER, MARKETS_PAGE_SIZE, get_coingecko_client, get_markets
from vce.settings import COIN_API_URL


def test_get_markets_returns_catalogue_fields_and_price():
    markets = {
        "bitcoin": market_item(
            "bitcoin", price=95123.45, name="Bitcoin", image="https://img.test/btc.png", max_supply=21000000
        )
    }

    [data] = asyncio.run(get_markets(coingecko_client(markets), ["bitcoin"]))

    assert (data.id, data.name, data.symbol, data.image_url) == (
        "bitcoin",
        "Bitcoin",
        "bit",
        "https://img.test/btc.png",
    )
    assert data.max_supply == Decimal(21000000) and isinstance(data.max_supply, Decimal)
    assert data.price_ts == datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
    # Parsed from the JSON text as a Decimal: no float rounding on the way
    assert data.price == Decimal("95123.45") and isinstance(data.price, Decimal)


@pytest.mark.parametrize("field, attribute", [("current_price", "price"), ("last_updated", "price_ts")])
def test_coin_without_price_or_time_is_still_returned(field, attribute):
    item = market_item("bitcoin")
    item[field] = None

    [data] = asyncio.run(get_markets(coingecko_client({"bitcoin": item}), ["bitcoin"]))

    assert data.id == "bitcoin"
    assert getattr(data, attribute) is None


def test_unknown_id_is_missing_from_the_result():
    markets = {"bitcoin": market_item("bitcoin")}

    result = asyncio.run(get_markets(coingecko_client(markets), ["bitcoin", "bitcon"]))

    assert [d.id for d in result] == ["bitcoin"]


def test_ids_are_asked_for_in_batches_that_fit_on_one_page():
    ids = [f"coin-{i}" for i in range(MARKETS_PAGE_SIZE + 10)]
    markets = {id: market_item(id) for id in ids}
    requests: list[httpx.Request] = []

    result = asyncio.run(get_markets(coingecko_client(markets, requests), ids))

    assert len(result) == len(ids)
    assert [len(r.url.params["ids"].split(",")) for r in requests] == [MARKETS_PAGE_SIZE, 10]
    assert {(r.url.params["per_page"], r.url.params["page"]) for r in requests} == {
        (str(MARKETS_PAGE_SIZE), "1")
    }
    assert {r.url.params["vs_currency"] for r in requests} == {"usd"}


def test_error_response_raises():
    client = coingecko_client({"bitcoin": market_item("bitcoin")}, status_code=429)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(get_markets(client, ["bitcoin"]))


def test_client_sends_the_api_key_only_when_one_is_set():
    with_key = get_coingecko_client(api_key="demo-key")
    without_key = get_coingecko_client(api_key=None)

    assert with_key.headers[API_KEY_HEADER] == "demo-key"
    assert API_KEY_HEADER not in without_key.headers
    assert with_key.base_url == without_key.base_url == COIN_API_URL + "/"
