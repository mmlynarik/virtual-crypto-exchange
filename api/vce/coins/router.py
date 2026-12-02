from fastapi import APIRouter, HTTPException

from vce.coins import services
from vce.coins.exceptions import CoinNotFound
from vce.coins.schemas import CoinResponse
from vce.dependencies import UnitOfWork

router = APIRouter(prefix="/coins", tags=["coins"])


@router.get("")
async def get_catalogue(uow: UnitOfWork) -> list[CoinResponse]:
    """The coins the exchange lists. Read-only: the sync process keeps the catalogue (see coins/catalogue.py)."""
    coins = await services.get_catalogue(uow)
    return [CoinResponse.model_validate(c) for c in coins]


@router.get("/{id}")
async def get_coin(id: str, uow: UnitOfWork) -> CoinResponse:
    try:
        coin = await services.get_coin(id, uow)
    except CoinNotFound:
        raise HTTPException(status_code=404, detail=f"Coin {id} is not in the catalogue")
    return CoinResponse.model_validate(coin)
