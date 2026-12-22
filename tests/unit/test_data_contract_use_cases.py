import uuid
from datetime import datetime, timezone

import pytest

from backend.domain.entities.data_contract import DataContract
from backend.use_cases.data_contract.create import CreateDataContractUseCase
from backend.use_cases.data_contract.titles import ContractTitleTaken
from backend.use_cases.data_contract.update import UpdateDataContractUseCase

NOW = datetime.now(tz=timezone.utc)
DOMAIN_ID = uuid.uuid4()
METADATA = dict(
    description={"purpose": "p", "usage": "", "limitations": ""},
    team_members=[{"username": "a", "name": "", "role": ""}],
    support=[{"channel": "c", "url": "", "tool": "", "scope": ""}],
    servers=[{"server": "s", "type": "local", "path": "./a", "format": "csv"}],
)
VALUES = dict(version="1.0.0", owner="alice", domain_id=DOMAIN_ID, tier=2, status="draft",
              models={"fields": []}, servicelevels={}, **METADATA)


def make_contract(**kwargs) -> DataContract:
    defaults = dict(
        id=uuid.uuid4(),
        title="T",
        version="1.0.0",
        owner="o",
        domain="d",
        domain_id=DOMAIN_ID,
        tier=3,
        status="draft",
        models={"fields": []},
        servicelevels={"freshness": "", "availability": "", "retention": "", "latency": ""},
        created_at=NOW,
        updated_at=NOW,
    )
    return DataContract(**{**defaults, **kwargs})


@pytest.fixture
def repo(contract_repo):
    """Holds a draft, so an update reaches the write."""
    contract_repo.get_by_id_for_update.return_value = make_contract()
    return contract_repo


async def test_create_passes_the_values_to_the_repository(repo):
    repo.create.return_value = make_contract(title="Orders")
    result = await CreateDataContractUseCase(repo).execute(title="Orders", **VALUES)
    assert result.title == "Orders"
    assert repo.create.call_args.kwargs == {"title": "Orders", **VALUES}


async def test_update_passes_the_values_to_the_repository(repo):
    cid = uuid.uuid4()
    repo.update.return_value = make_contract(title="Updated")
    result = await UpdateDataContractUseCase(repo).execute(cid, {"title": "Updated", **VALUES})
    assert result.current.title == "Updated"
    assert repo.update.call_args.kwargs == {"contract_id": cid, "title": "Updated", **VALUES}


@pytest.mark.parametrize("execute", [
    lambda repo: CreateDataContractUseCase(repo).execute(title="", **VALUES),
    lambda repo: UpdateDataContractUseCase(repo).execute(uuid.uuid4(), {"title": ""}),
], ids=["create", "update"])
async def test_empty_title_is_rejected(repo, execute):
    with pytest.raises(ValueError, match="title"):
        await execute(repo)
    repo.create.assert_not_called()
    repo.update.assert_not_called()


@pytest.mark.parametrize("title", ["Exposição", "exposicao", "EXPOSIÇÃO!"])
async def test_create_refuses_a_title_with_the_file_of_another(repo, title):
    repo.list_by_domain_id.return_value = [make_contract(title="Exposição", status="retired")]
    with pytest.raises(ContractTitleTaken, match="'Exposição'.*exposicao.yaml"):
        await CreateDataContractUseCase(repo).execute(title=title, **VALUES)
    repo.list_by_domain_id.assert_awaited_once_with(DOMAIN_ID)
    repo.create.assert_not_called()


async def test_a_title_without_letters_or_digits_is_rejected(repo):
    with pytest.raises(ValueError, match="letter or digit"):
        await CreateDataContractUseCase(repo).execute(title="???", **VALUES)
    repo.create.assert_not_called()


@pytest.mark.parametrize("change", [{"title": "Exposicao"}, {"domain_id": uuid.uuid4()}],
                         ids=["renamed", "moved"])
async def test_update_refuses_the_file_of_another_contract(repo, change):
    current = make_contract(title="Exposição" if "domain_id" in change else "Orders")
    repo.get_by_id_for_update.return_value = current
    repo.list_by_domain_id.return_value = [make_contract(title="Exposição")]
    with pytest.raises(ContractTitleTaken):
        await UpdateDataContractUseCase(repo).execute(current.id, change)
    repo.list_by_domain_id.assert_awaited_once_with(change.get("domain_id", DOMAIN_ID))
    repo.update.assert_not_called()


@pytest.mark.parametrize("change", [{"title": "Exposição"}, {"owner": "bob"}],
                         ids=["accents only", "same title"])
async def test_contracts_that_already_share_a_file_stay_editable(repo, change):
    current = make_contract(title="Exposicao")
    repo.get_by_id_for_update.return_value = current
    repo.list_by_domain_id.return_value = [current, make_contract(title="Exposicao")]
    repo.update.return_value = current
    await UpdateDataContractUseCase(repo).execute(current.id, change)
    repo.update.assert_awaited_once()
