from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class CoinResponse(BaseModel):
    """A coin of the catalogue. No prices: they reach the web app through the endpoints that use them."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    symbol: str
    image_url: str | None
    max_supply: Decimal | None
