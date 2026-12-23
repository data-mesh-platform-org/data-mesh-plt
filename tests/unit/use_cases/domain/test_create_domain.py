import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from backend.domain.entities.domain import Domain, RemovedDomain
from backend.domain.interfaces.domain_repository import UnknownUser
from backend.use_cases.domain.create import CreateDomainUseCase
from backend.use_cases.domain.names import DomainNameTaken


async def test_create_domain_returns_domain():
    domain = Domain(id=uuid.uuid4(), name="Sales")
    repo = AsyncMock()
    repo.create.return_value = domain
    use_case = CreateDomainUseCase(repo)
    result = await use_case.execute(name="Sales")
    repo.create.assert_called_once_with("Sales", "", None)
    assert result.name == "Sales"


async def test_create_domain_raises_on_empty_name():
    use_case = CreateDomainUseCase(AsyncMock())
    with pytest.raises(HTTPException) as exc:
        await use_case.execute(name="")
    assert exc.value.status_code == 400


async def test_create_domain_raises_on_whitespace_only_name():
    use_case = CreateDomainUseCase(AsyncMock())
    with pytest.raises(HTTPException) as exc:
        await use_case.execute(name="   ")
    assert exc.value.status_code == 400


async def test_create_domain_strips_surrounding_whitespace():
    domain = Domain(id=uuid.uuid4(), name="Finance")
    repo = AsyncMock()
    repo.create.return_value = domain
    use_case = CreateDomainUseCase(repo)
    await use_case.execute(name="  Finance  ")
    repo.create.assert_called_once_with("Finance", "", None)


async def test_create_domain_keeps_the_accents_of_the_name():
    repo = AsyncMock()
    repo.list.return_value = [Domain(id=uuid.uuid4(), name="Sales")]
    await CreateDomainUseCase(repo).execute(name="Coração")
    repo.create.assert_called_once_with("Coração", "", None)


@pytest.mark.parametrize("name", ["Coração", "coracao", "CORAÇÃO!"])
async def test_create_domain_refuses_a_name_with_the_slug_of_another(name):
    repo = AsyncMock()
    repo.list.return_value = [Domain(id=uuid.uuid4(), name="Coração")]
    with pytest.raises(DomainNameTaken, match="'Coração'.*'coracao'"):
        await CreateDomainUseCase(repo).execute(name=name)
    repo.create.assert_not_awaited()


async def test_create_domain_refuses_a_name_without_letters_or_digits():
    repo = AsyncMock()
    with pytest.raises(ValueError, match="letter or digit"):
        await CreateDomainUseCase(repo).execute(name="???")
    repo.create.assert_not_awaited()


async def test_create_domain_says_when_its_owner_is_unknown():
    repo = AsyncMock()
    repo.create.side_effect = UnknownUser()
    with pytest.raises(HTTPException) as exc:
        await CreateDomainUseCase(repo).execute(name="Sales", owner_id=uuid.uuid4())
    assert (exc.value.status_code, exc.value.detail) == (404, "User not found")


async def test_create_domain_refuses_the_schemas_of_a_renamed_domain():
    # Created as "Riscos": its schemas keep that name.
    repo = AsyncMock()
    repo.list.return_value = [
        Domain(id=uuid.uuid4(), name="Crédito", schema_name="riscos")
    ]
    with pytest.raises(DomainNameTaken, match="'Crédito'.*g_riscos"):
        await CreateDomainUseCase(repo).execute(name="Riscos")
    repo.create.assert_not_awaited()


async def test_create_domain_waits_for_the_schemas_of_a_deleted_one():
    repo = AsyncMock()
    repo.list_removed.return_value = [RemovedDomain(uuid.uuid4(), "Riscos", "riscos")]
    with pytest.raises(DomainNameTaken, match="deleted domain 'Riscos'.*g_riscos"):
        await CreateDomainUseCase(repo).execute(name="riscos")
    repo.create.assert_not_awaited()


async def test_create_domain_ignores_a_deleted_one_that_never_had_schemas():
    repo = AsyncMock()
    repo.list_removed.return_value = [RemovedDomain(uuid.uuid4(), "Riscos", None)]
    await CreateDomainUseCase(repo).execute(name="Riscos")
    repo.create.assert_awaited_once()
