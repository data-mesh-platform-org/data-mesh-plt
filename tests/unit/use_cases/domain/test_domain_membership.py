import uuid
from contextlib import nullcontext
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from backend.domain.interfaces.domain_repository import AlreadyMember, UnknownUser
from backend.use_cases.domain.add_member import AddDomainMemberUseCase
from backend.use_cases.domain.remove_member import RemoveDomainMemberUseCase


async def test_add_member_calls_repo():
    repo = AsyncMock()
    repo.get_by_id.return_value = object()
    use_case = AddDomainMemberUseCase(repo)
    await use_case.execute(domain_id=uuid.uuid4(), user_id=uuid.uuid4())
    repo.add_member.assert_called_once()


async def test_add_member_passes_correct_ids_to_repo():
    domain_id = uuid.uuid4()
    user_id = uuid.uuid4()
    repo = AsyncMock()
    repo.get_by_id.return_value = object()
    await AddDomainMemberUseCase(repo).execute(domain_id=domain_id, user_id=user_id)
    repo.add_member.assert_called_once_with(domain_id=domain_id, user_id=user_id, role="member")


async def test_add_member_raises_404_when_domain_not_found():
    repo = AsyncMock()
    repo.get_by_id.return_value = None
    use_case = AddDomainMemberUseCase(repo)
    with pytest.raises(HTTPException) as exc:
        await use_case.execute(domain_id=uuid.uuid4(), user_id=uuid.uuid4())
    assert exc.value.status_code == 404


async def test_remove_member_calls_repo():
    repo = AsyncMock()
    repo.transaction = MagicMock(side_effect=nullcontext)
    repo.lock_roles.return_value = {}
    use_case = RemoveDomainMemberUseCase(repo)
    await use_case.execute(domain_id=uuid.uuid4(), user_id=uuid.uuid4())
    repo.remove_member.assert_called_once()


@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (AlreadyMember(), 409, "This person is already a member of this domain"),
        (UnknownUser(), 404, "User not found"),
    ],
)
async def test_add_member_says_why_it_was_refused(error, status, detail):
    repo = AsyncMock()
    repo.get_by_id.return_value = object()
    repo.add_member.side_effect = error
    with pytest.raises(HTTPException) as exc:
        await AddDomainMemberUseCase(repo).execute(uuid.uuid4(), uuid.uuid4())
    assert (exc.value.status_code, exc.value.detail) == (status, detail)
