from datetime import datetime
from decimal import Decimal


class Coin:
    """A coin in the catalogue: what it is, never what it's worth. Its prices are CoinPrice rows."""

    def __init__(self, id: str, name: str, symbol: str, image_url: str | None, max_supply: Decimal | None):
        self.id = id
        self.name = name
        self.symbol = symbol
        self.image_url = image_url
        self.max_supply = max_supply

    def __repr__(self) -> str:
        return f"Coin(id={self.id!r}, symbol={self.symbol!r}, name={self.name!r})"


class CoinPrice:
    """A coin's price as of ts, which is CoinGecko's last_updated for it. The newest one is the current price."""

    def __init__(self, coin_id: str, ts: datetime, price: Decimal):
        self.coin_id = coin_id
        self.ts = ts
        self.price = price

    def __repr__(self) -> str:
        return f"CoinPrice(coin_id={self.coin_id!r}, ts={self.ts!r}, price={self.price!r})"
