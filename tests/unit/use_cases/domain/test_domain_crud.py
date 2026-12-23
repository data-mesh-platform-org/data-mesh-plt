import uuid
from contextlib import nullcontext
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from backend.domain.entities.domain import Domain, DomainMember, RemovedDomain
from backend.domain.value_objects.domain_role import DomainRole
from backend.use_cases.domain.delete import DeleteDomainUseCase
from backend.use_cases.domain.list import ListDomainsUseCase
from backend.use_cases.domain.names import DomainNameTaken
from backend.use_cases.domain.remove_member import RemoveDomainMemberUseCase
from backend.use_cases.domain.update import UpdateDomainUseCase
from backend.use_cases.domain.update_member import UpdateDomainMemberUseCase


def _domain():
    return Domain(id=uuid.uuid4(), name="Sales")


# ── Delete ───────────────────────────────────────────────────────────────────


async def test_delete_domain_returns_true():
    repo = AsyncMock()
    repo.delete.return_value = True
    domain_id, admin = uuid.uuid4(), uuid.uuid4()
    result = await DeleteDomainUseCase(repo).execute(domain_id, admin)
    assert result is True
    repo.delete.assert_awaited_once_with(domain_id, admin)


async def test_delete_domain_returns_false_when_not_found():
    repo = AsyncMock()
    repo.delete.return_value = False
    result = await DeleteDomainUseCase(repo).execute(uuid.uuid4(), uuid.uuid4())
    assert result is False


# ── List ─────────────────────────────────────────────────────────────────────


async def test_list_domains_returns_all():
    repo = AsyncMock()
    domains = [_domain(), _domain()]
    repo.list.return_value = domains
    result = await ListDomainsUseCase(repo).execute()
    assert result == domains


async def test_list_domains_returns_empty():
    repo = AsyncMock()
    repo.list.return_value = []
    result = await ListDomainsUseCase(repo).execute()
    assert result == []


# ── Update ───────────────────────────────────────────────────────────────────


async def test_update_domain_returns_updated():
    repo = AsyncMock()
    domain = _domain()
    repo.update.return_value = domain
    result = await UpdateDomainUseCase(repo).execute(
        domain_id=domain.id, name="Updated"
    )
    repo.update.assert_called_once_with(
        domain_id=domain.id, name="Updated", description=None
    )
    assert result is domain


async def test_update_domain_returns_none_when_not_found():
    repo = AsyncMock()
    repo.update.return_value = None
    result = await UpdateDomainUseCase(repo).execute(domain_id=uuid.uuid4())
    assert result is None


async def test_rename_domain_refuses_the_slug_of_another():
    repo = AsyncMock()
    domain = _domain()
    repo.get_by_id.return_value = domain
    repo.list.return_value = [domain, Domain(id=uuid.uuid4(), name="Coração")]
    with pytest.raises(DomainNameTaken):
        await UpdateDomainUseCase(repo).execute(domain_id=domain.id, name="Coracao")
    repo.update.assert_not_awaited()


async def test_rename_domain_may_only_change_its_own_accents():
    repo = AsyncMock()
    domain = Domain(id=uuid.uuid4(), name="Coracao")
    repo.get_by_id.return_value = domain
    repo.list.return_value = [domain]
    await UpdateDomainUseCase(repo).execute(domain_id=domain.id, name="Coração")
    repo.update.assert_awaited_once()


async def test_a_domain_that_already_shares_a_slug_stays_editable():
    # The form sends the name along with every edit.
    repo = AsyncMock()
    domain = Domain(id=uuid.uuid4(), name="Coracao")
    repo.get_by_id.return_value = domain
    repo.list.return_value = [domain, Domain(id=uuid.uuid4(), name="Coração")]
    await UpdateDomainUseCase(repo).execute(
        domain_id=domain.id, name="Coracao", description="new"
    )
    repo.update.assert_awaited_once()


# ── UpdateMember ─────────────────────────────────────────────────────────────

OLGA, ANA = uuid.uuid4(), uuid.uuid4()


def _with_roles(roles: dict | None) -> AsyncMock:
    """The repository of a domain whose members have these roles; None when there is
    no such domain."""
    repo = AsyncMock()
    repo.transaction = MagicMock(side_effect=nullcontext)
    repo.lock_roles.return_value = roles
    return repo


@pytest.mark.parametrize("role", list(DomainRole))
async def test_a_member_gets_the_new_role(role):
    domain_id, user_id = uuid.uuid4(), uuid.uuid4()
    repo = _with_roles({OLGA: DomainRole.OWNER, user_id: DomainRole.MEMBER})
    member = DomainMember(user_id=user_id, username="alice", role=role)
    repo.update_member_role.return_value = member
    result = await UpdateDomainMemberUseCase(repo).execute(
        domain_id=domain_id, user_id=user_id, role=role
    )
    assert result is member
    repo.update_member_role.assert_awaited_once_with(
        domain_id=domain_id, user_id=user_id, role=role
    )


@pytest.mark.parametrize("roles", [{OLGA: DomainRole.OWNER}, None])
async def test_update_member_raises_404_when_member_not_found(roles):
    repo = _with_roles(roles)
    repo.update_member_role.return_value = None
    with pytest.raises(HTTPException) as exc:
        await UpdateDomainMemberUseCase(repo).execute(
            domain_id=uuid.uuid4(), user_id=uuid.uuid4(), role=DomainRole.MEMBER
        )
    assert exc.value.status_code == 404


# ── The last Owner ───────────────────────────────────────────────────────────


async def _step_down(repo, role: DomainRole | None):
    """Olga gets `role`, or leaves the domain with None."""
    if role is None:
        return await RemoveDomainMemberUseCase(repo).execute(uuid.uuid4(), OLGA)
    return await UpdateDomainMemberUseCase(repo).execute(uuid.uuid4(), OLGA, role)


_STEPS_DOWN = [None, DomainRole.MEMBER, DomainRole.STEWARD]


@pytest.mark.parametrize("role", _STEPS_DOWN)
async def test_a_domain_keeps_its_only_owner(role):
    repo = _with_roles({OLGA: DomainRole.OWNER, ANA: DomainRole.STEWARD})
    with pytest.raises(HTTPException) as exc:
        await _step_down(repo, role)
    assert (exc.value.status_code, exc.value.detail) == (
        409,
        "This is the domain's only Owner. Name another one first.",
    )
    repo.update_member_role.assert_not_awaited()
    repo.remove_member.assert_not_awaited()


@pytest.mark.parametrize("role", _STEPS_DOWN)
async def test_one_of_two_owners_steps_down(role):
    repo = _with_roles({OLGA: DomainRole.OWNER, ANA: DomainRole.OWNER})
    await _step_down(repo, role)
    write = repo.update_member_role if role else repo.remove_member
    write.assert_awaited_once()


async def test_the_only_owner_may_be_named_owner_again():
    repo = _with_roles({OLGA: DomainRole.OWNER})
    await _step_down(repo, DomainRole.OWNER)
    repo.update_member_role.assert_awaited_once()


@pytest.mark.parametrize("roles", [{ANA: DomainRole.OWNER}, {}, None])
async def test_removing_someone_who_is_not_a_member_changes_nothing(roles):
    await _step_down(_with_roles(roles), None)


async def test_renaming_a_domain_takes_no_schemas():
    # It keeps its own, so whose schemas carry the new name does not matter.
    repo = AsyncMock()
    domain = Domain(id=uuid.uuid4(), name="Sales", schema_name="sales")
    renamed = Domain(id=uuid.uuid4(), name="Crédito", schema_name="riscos")
    repo.get_by_id.return_value = domain
    repo.list.return_value = [domain, renamed]
    repo.list_removed.return_value = [RemovedDomain(uuid.uuid4(), "Riscos", "riscos")]
    await UpdateDomainUseCase(repo).execute(domain_id=domain.id, name="Riscos")
    repo.update.assert_awaited_once()
