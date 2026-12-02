from collections.abc import Sequence

from httpx import AsyncClient

from vce.coins.catalogue import CATALOGUE_COIN_IDS
from vce.coins.coingecko import get_markets
from vce.coins.domain import Coin, CoinPrice
from vce.coins.exceptions import CoinNotFound
from vce.uow import AbstractUnitOfWork
from vce.utils import get_logger

LOGGER = get_logger(__name__)


async def sync_coins(
    uow: AbstractUnitOfWork, coin_client: AsyncClient, coin_ids: Sequence[str] = CATALOGUE_COIN_IDS
) -> None:
    """Bring the catalogue in line with coin_ids and append each coin's current price. CoinGecko is asked
    first, outside the transaction, so no database connection is held while it answers. One transaction, coins
    first, so a new coin's first price always finds its coin."""
    synced = await get_markets(coin_client, coin_ids)
    missing = sorted(set(coin_ids) - {d.id for d in synced})
    if missing:
        LOGGER.warning("CoinGecko returned no data for %s", missing)
    coins = [
        Coin(id=d.id, name=d.name, symbol=d.symbol, image_url=d.image_url, max_supply=d.max_supply)
        for d in synced
    ]
    # A coin without a price or its time is still listed, only no price is stored for it
    prices = [
        CoinPrice(coin_id=d.id, ts=d.price_ts, price=d.price)
        for d in synced
        if d.price is not None and d.price_ts is not None
    ]
    async with uow:
        await uow.coins.upsert(coins)
        await uow.coin_prices.add(prices)
        await uow.commit()
    LOGGER.info("Synced %d coins and %d prices", len(coins), len(prices))


async def get_catalogue(uow: AbstractUnitOfWork) -> list[Coin]:
    async with uow:
        return await uow.coins.list()


async def get_coin(id: str, uow: AbstractUnitOfWork) -> Coin:
    async with uow:
        coin = await uow.coins.get_by_id(id)
    if coin is None:
        raise CoinNotFound(f"Coin {id} is not in the catalogue")
    return coin
