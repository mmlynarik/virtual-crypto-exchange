"""Sign-up against the Postgres test database: the user and its default watchlist are stored in one commit,
which the foreign key from watchlist to user only allows with the user inserted first."""

import pytest

from tests.fakes import coin
from vce.auth import services
from vce.auth.schemas import EmailRegisterCredentials
from vce.uow import SqlAlchemyUnitOfWork

pytestmark = [pytest.mark.anyio, pytest.mark.db]


async def test_password_sign_up_stores_the_default_watchlist(uow: SqlAlchemyUnitOfWork):
    async with uow:
        await uow.coins.upsert([coin("bitcoin"), coin("ethereum")])
        await uow.commit()

    register = EmailRegisterCredentials(email="a@example.com", password="correct horse")
    response = await services.register_with_password(register, uow)

    async with uow:
        watchlist = await uow.watchlists.get(response.user_id)
    assert watchlist is not None
    assert watchlist.coin_ids == ["bitcoin", "ethereum"]
