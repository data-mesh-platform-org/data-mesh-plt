import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from backend.domain.domain_access import can_delete_products
from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.email import Email
from backend.domain.value_objects.user_role import UserRole
from backend.interface.permissions import (
    domain_role,
    domain_roles,
    ensure_may_change_product,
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


async def test_the_callers_role_in_each_of_their_domains():
    risco, vendas = uuid.uuid4(), uuid.uuid4()
    db = AsyncMock()
    db.fetch.return_value = [
        {"domain_id": risco, "role": "owner"},
        {"domain_id": vendas, "role": "member"},
    ]
    assert await domain_roles(uuid.uuid4(), db) == {
        risco: DomainRole.OWNER,
        vendas: DomainRole.MEMBER,
    }
    db.fetch.assert_awaited_once()


@pytest.mark.parametrize(("stored", "role"), [("steward", DomainRole.STEWARD), (None, None)])
async def test_the_callers_role_in_one_domain(stored, role):
    db = AsyncMock()
    db.fetchval.return_value = stored
    assert await domain_role(uuid.uuid4(), uuid.uuid4(), db) is role


RISCO, VENDAS = uuid.uuid4(), uuid.uuid4()


async def _change(domain_ids, *rule, admin=False):
    """The caller is Risco's Owner and Vendas's Steward."""
    db = AsyncMock()
    db.fetch.return_value = [
        {"domain_id": RISCO, "role": "owner"},
        {"domain_id": VENDAS, "role": "steward"},
    ]
    user = _make_user(UserRole.PLATFORM_ADMIN if admin else UserRole.DATA_CONSUMER)
    await ensure_may_change_product(user, db, domain_ids, *rule)


async def test_a_product_rule_holds_in_every_domain_it_touches():
    await _change({RISCO, VENDAS})
    await _change({RISCO}, can_delete_products)
    with pytest.raises(HTTPException) as exc:
        await _change({RISCO, VENDAS}, can_delete_products)
    assert (exc.value.status_code, exc.value.detail) == (
        403,
        "Only an Owner of its domain or a platform admin can delete a product",
    )


async def test_an_admin_changes_the_products_of_any_domain():
    await _change({uuid.uuid4()}, admin=True)
    with pytest.raises(HTTPException) as exc:
        await _change({RISCO, uuid.uuid4()})
    assert (exc.value.status_code, exc.value.detail) == (
        403,
        "Only Owners and Stewards of its domain can change a product",
    )
