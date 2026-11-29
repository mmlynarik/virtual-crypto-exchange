"""UsersRepository and the user table's constraints, against the Postgres test database."""

import pytest
from sqlalchemy.exc import IntegrityError

from tests.fakes import GITHUB_ID
from vce.uow import SqlAlchemyUnitOfWork, UniqueViolation
from vce.user.domain import User

pytestmark = [pytest.mark.anyio, pytest.mark.db]


async def test_stored_user_is_found_by_email_and_by_github_id(uow: SqlAlchemyUnitOfWork):
    user = User.from_github(github_id=GITHUB_ID, email="octo@example.com")
    async with uow:
        await uow.users.add(user)
        await uow.commit()

    async with uow:
        by_email = await uow.users.get_by_email("octo@example.com")
        by_github_id = await uow.users.get_by_github_id(GITHUB_ID)

    assert by_email is not None and by_email.id == user.id
    assert by_github_id is not None and by_github_id.id == user.id
    assert by_email.created_at is not None  # the server default filled it in


async def test_unknown_user_is_not_found(uow: SqlAlchemyUnitOfWork):
    async with uow:
        assert await uow.users.get_by_email("nobody@example.com") is None
        assert await uow.users.get_by_github_id(GITHUB_ID) is None


async def test_uppercase_email_rejected_by_the_check_constraint(uow: SqlAlchemyUnitOfWork):
    async with uow:
        await uow.users.add(User.from_github(github_id=GITHUB_ID, email="Octo@Example.com"))
        with pytest.raises(IntegrityError, match="ck_user_email_lowercase"):
            await uow.commit()


async def test_unique_violation_leaves_the_transaction_usable(uow: SqlAlchemyUnitOfWork):
    """The unit of work's rollback returns to the savepoint, so the test's outer transaction goes on."""
    async with uow:
        await uow.users.add(User.from_github(github_id=GITHUB_ID, email="octo@example.com"))
        await uow.commit()

    async with uow:
        await uow.users.add(User.from_github(github_id=GITHUB_ID + 1, email="octo@example.com"))
        with pytest.raises(UniqueViolation):
            await uow.commit()
        # Same block, after the rollback: the first user is still there, the second never was
        assert await uow.users.get_by_github_id(GITHUB_ID) is not None
        assert await uow.users.get_by_github_id(GITHUB_ID + 1) is None


async def test_each_test_starts_with_an_empty_database(uow: SqlAlchemyUnitOfWork):
    """The other tests committed users; the outer transaction rolled them back."""
    async with uow:
        assert await uow.users.get_by_email("octo@example.com") is None
