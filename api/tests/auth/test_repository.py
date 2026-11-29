"""RefreshTokenRepository and the refresh_token table, against the Postgres test database. Two consume() calls
racing on separate connections can't happen in these tests (one connection per test): that stays on the fakes.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from tests.fakes import GITHUB_ID
from vce.auth.domain import RefreshToken
from vce.auth.orm import refresh_token_table
from vce.auth.security import create_refresh_token
from vce.uow import SqlAlchemyUnitOfWork
from vce.user.domain import User

pytestmark = [pytest.mark.anyio, pytest.mark.db]


async def add_user(uow: SqlAlchemyUnitOfWork, github_id: int = GITHUB_ID) -> User:
    user = User.from_github(github_id=github_id, email=f"user{github_id}@example.com")
    async with uow:
        await uow.users.add(user)
        await uow.commit()
    return user


async def add_tokens(uow: SqlAlchemyUnitOfWork, *tokens: RefreshToken) -> None:
    async with uow:
        for token in tokens:
            await uow.refresh_tokens.add(token)
        await uow.commit()


def expired(token: RefreshToken) -> RefreshToken:
    token.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    return token


async def stored_jtis(uow: SqlAlchemyUnitOfWork) -> set[uuid.UUID]:
    """Read in a block of its own, so the session's identity map can't answer from memory."""
    async with uow:
        result = await uow.session.execute(select(refresh_token_table.c.jti))
        return set(result.scalars())


async def test_consume_returns_the_token_once(uow: SqlAlchemyUnitOfWork):
    user = await add_user(uow)
    token = create_refresh_token(user.id, uuid.uuid7())
    await add_tokens(uow, token)

    async with uow:
        consumed = await uow.refresh_tokens.consume(token.jti)
        await uow.commit()
    async with uow:
        consumed_again = await uow.refresh_tokens.consume(token.jti)

    assert consumed is not None
    assert (consumed.jti, consumed.user_id, consumed.token) == (token.jti, user.id, token.token)
    assert consumed_again is None  # the service reads this as reuse and revokes the family
    assert await stored_jtis(uow) == set()


async def test_consume_of_an_unknown_token_returns_none(uow: SqlAlchemyUnitOfWork):
    async with uow:
        assert await uow.refresh_tokens.consume(uuid.uuid7()) is None


async def test_revoke_family_deletes_only_that_family(uow: SqlAlchemyUnitOfWork):
    user = await add_user(uow)
    family, other_family = uuid.uuid7(), uuid.uuid7()
    first, second = create_refresh_token(user.id, family), create_refresh_token(user.id, family)
    other = create_refresh_token(user.id, other_family)
    await add_tokens(uow, first, second, other)

    async with uow:
        await uow.refresh_tokens.revoke_family(family)
        await uow.commit()

    assert await stored_jtis(uow) == {other.jti}


async def test_delete_expired_for_user_keeps_valid_tokens_and_other_users(uow: SqlAlchemyUnitOfWork):
    user, other_user = await add_user(uow), await add_user(uow, GITHUB_ID + 1)
    expired_token = expired(create_refresh_token(user.id, uuid.uuid7()))
    valid_token = create_refresh_token(user.id, uuid.uuid7())
    other_users_expired = expired(create_refresh_token(other_user.id, uuid.uuid7()))
    await add_tokens(uow, expired_token, valid_token, other_users_expired)

    async with uow:
        await uow.refresh_tokens.delete_expired_for_user(user.id)
        await uow.commit()

    assert await stored_jtis(uow) == {valid_token.jti, other_users_expired.jti}


async def test_deleting_a_user_deletes_their_tokens(uow: SqlAlchemyUnitOfWork):
    """The refresh_token.user_id foreign key cascades; the ORM relationship relies on it (passive_deletes)."""
    user, other_user = await add_user(uow), await add_user(uow, GITHUB_ID + 1)
    other_users_token = create_refresh_token(other_user.id, uuid.uuid7())
    await add_tokens(uow, create_refresh_token(user.id, uuid.uuid7()), other_users_token)

    async with uow:
        stored_user = await uow.users.get_by_id(user.id)
        await uow.session.delete(stored_user)
        await uow.commit()

    assert await stored_jtis(uow) == {other_users_token.jti}
