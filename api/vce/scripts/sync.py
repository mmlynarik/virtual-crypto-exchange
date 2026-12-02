"""`vce-sync`: keep coin prices fresh. Runs forever, one sync per interval, in a container of its own."""

import asyncio
import logging

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from vce.coins.coingecko import get_coingecko_client
from vce.coins.services import sync_coins
from vce.orm import start_orm_mappers
from vce.settings import BACKEND_DB_URL, COIN_SYNC_INTERVAL_SECONDS
from vce.uow import SqlAlchemyUnitOfWork
from vce.utils import get_logger

LOGGER = get_logger(__name__)


async def run() -> None:
    start_orm_mappers()
    engine = create_async_engine(BACKEND_DB_URL)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    LOGGER.info("Syncing coin prices every %d s", COIN_SYNC_INTERVAL_SECONDS)
    try:
        async with get_coingecko_client() as coin_client:
            while True:
                try:
                    await sync_coins(SqlAlchemyUnitOfWork(sessionmaker), coin_client)
                except Exception:
                    # CoinGecko down or rate-limited, or the database not migrated yet: retry on the next run
                    LOGGER.exception("Price sync failed")
                # Measured from the end of a run, so runs never overlap however slow CoinGecko is
                await asyncio.sleep(COIN_SYNC_INTERVAL_SECONDS)
    finally:
        await engine.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
    asyncio.run(run())
