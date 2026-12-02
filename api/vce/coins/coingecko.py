import json
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Self

from httpx import AsyncClient
from pydantic.dataclasses import dataclass

from vce.settings import COIN_API_KEY, COIN_API_URL, VS_CURRENCY

MARKETS_PAGE_SIZE = 250
API_KEY_HEADER = "x-cg-demo-api-key"


@dataclass(frozen=True)
class CoinSyncData:
    """One coin as CoinGecko's /coins/markets describes it: its catalogue data and its current price. price and
    price_ts are None when CoinGecko gave none. Plain values only, so this module knows nothing of the domain:
    sync_coins turns them into a Coin and a CoinPrice."""

    id: str
    name: str
    symbol: str
    image_url: str | None
    max_supply: Decimal | None
    price: Decimal | None
    price_ts: datetime | None

    @classmethod
    def from_json(cls, item: dict[str, Any]) -> Self:
        """JSON numbers arrive as Decimal or int, and times as ISO strings: pydantic converts both."""
        return cls(
            id=item["id"],
            name=item["name"],
            symbol=item["symbol"],
            image_url=item["image"],
            max_supply=item["max_supply"],
            price=item["current_price"],
            price_ts=item["last_updated"],
        )


def get_coingecko_client(api_key: str | None = COIN_API_KEY) -> AsyncClient:
    """A client for CoinGecko's API, sending the Demo plan key when there is one. The caller closes it."""
    headers = {API_KEY_HEADER: api_key} if api_key else {}
    return AsyncClient(base_url=COIN_API_URL, headers=headers)


async def get_markets(
    coin_client: AsyncClient, ids: Sequence[str], vs_currency: str = VS_CURRENCY
) -> list[CoinSyncData]:
    """The coins CoinGecko knows among ids, each with its price in vs_currency. An unknown id is simply missing
    from the result. Raises httpx.HTTPStatusError for an error response, e.g. when rate-limited."""
    coins = []
    for start in range(0, len(ids), MARKETS_PAGE_SIZE):
        batch = ids[start : start + MARKETS_PAGE_SIZE]
        res = await coin_client.get(
            "/coins/markets",
            params={
                "ids": ",".join(batch),
                "vs_currency": vs_currency,
                "per_page": MARKETS_PAGE_SIZE,
                "page": 1,  # a batch never has more ids than fit on one page, so page 1 holds all of them
            },
        )
        res.raise_for_status()
        items = json.loads(res.text, parse_float=Decimal)  # Decimal straight from the JSON text, no float
        coins += [CoinSyncData.from_json(item) for item in items]
    return coins
