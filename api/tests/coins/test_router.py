"""The coins router's mapping: services monkeypatched, endpoint functions called directly."""

import asyncio
from decimal import Decimal

import pytest
from fastapi import HTTPException

from tests.fakes import FakeUnitOfWork
from vce.coins import router as coins_router
from vce.coins.domain import Coin
from vce.coins.exceptions import CoinNotFound
from vce.coins.schemas import CoinResponse

BITCOIN = Coin(
    id="bitcoin",
    name="Bitcoin",
    symbol="btc",
    image_url="https://img.test/btc.png",
    max_supply=Decimal(21000000),
)


def test_catalogue_is_returned_as_catalogue_fields_only(monkeypatch):
    async def get_catalogue(uow):
        return [BITCOIN]

    monkeypatch.setattr(coins_router.services, "get_catalogue", get_catalogue)

    response = asyncio.run(coins_router.get_catalogue(FakeUnitOfWork()))

    assert response == [CoinResponse.model_validate(BITCOIN)]
    assert set(CoinResponse.model_fields) == {"id", "name", "symbol", "image_url", "max_supply"}


def test_coin_is_returned(monkeypatch):
    async def get_coin(id, uow):
        return BITCOIN

    monkeypatch.setattr(coins_router.services, "get_coin", get_coin)

    assert asyncio.run(coins_router.get_coin("bitcoin", FakeUnitOfWork())).id == "bitcoin"


def test_unknown_coin_is_404(monkeypatch):
    async def get_coin(id, uow):
        raise CoinNotFound(id)

    monkeypatch.setattr(coins_router.services, "get_coin", get_coin)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(coins_router.get_coin("bitcon", FakeUnitOfWork()))
    assert exc.value.status_code == 404


def test_catalogue_is_read_only():
    routes = {(route.path, method) for route in coins_router.router.routes for method in route.methods}  # type: ignore[attr-defined]

    assert routes == {("/coins", "GET"), ("/coins/{id}", "GET")}
