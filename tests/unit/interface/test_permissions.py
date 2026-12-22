import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from backend.domain.entities.domain import Domain, DomainMember
from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.interface.permissions import (
    is_domain_member,
    may_manage_members,
    require_roles,
)


def _make_user(role: UserRole) -> User:
    return User(id=uuid.uuid4(), name="Alice", email=Email("alice@example.com"), role=role)


async def test_require_roles_passes_when_role_matches():
    user = _make_user(UserRole.PLATFORM_ADMIN)
    dep = require_roles(UserRole.PLATFORM_ADMIN)
    result = await dep(current_user=user)
    assert result is user


async def test_require_roles_raises_403_when_role_does_not_match():
    user = _make_user(UserRole.DATA_CONSUMER)
    dep = require_roles(UserRole.PLATFORM_ADMIN)
    with pytest.raises(HTTPException) as exc:
        await dep(current_user=user)
    assert exc.value.status_code == 403


async def test_require_roles_allows_any_of_multiple_roles():
    user = _make_user(UserRole.DATA_STEWARD)
    dep = require_roles(UserRole.PLATFORM_ADMIN, UserRole.DATA_STEWARD)
    result = await dep(current_user=user)
    assert result is user


@pytest.mark.parametrize(
    ("role", "owns", "member", "allowed"),
    [
        (UserRole.PLATFORM_ADMIN, False, False, True),
        (UserRole.DATA_CONSUMER, True, False, True),
        (UserRole.DATA_OWNER, False, True, True),
        (UserRole.DATA_OWNER, False, False, False),
        (UserRole.DATA_STEWARD, False, True, False),
        (UserRole.DATA_CONSUMER, False, True, False),
    ],
)
def test_who_may_manage_a_domains_members(role, owns, member, allowed):
    user = _make_user(role)
    domain = Domain(
        id=uuid.uuid4(),
        name="Risco",
        owner_id=user.id if owns else uuid.uuid4(),
        members=[DomainMember(user.id, "alice", DomainRole.MEMBER)] if member else [],
    )
    assert may_manage_members(user, domain) is allowed
