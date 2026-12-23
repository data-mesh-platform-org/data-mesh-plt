import logging
import uuid
from dataclasses import replace
from typing import Any, List

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from backend.domain.contract_access import (
    PUBLISHED_STATUSES,
    ContractActor,
    TransitionRefused,
    allowed_transitions,
    can_delete,
    can_edit,
    can_manage_stakeholders,
    can_read,
    can_receive,
    can_write,
    check_transition,
)
from backend.domain.contract_evolution import ContractEvolutionError
from backend.domain.entities.contract_stakeholder import ContractStakeholder
from backend.domain.entities.data_contract import DataContract
from backend.domain.entities.user import User
from backend.domain.value_objects.user_role import UserRole
from backend.infra.github_client import GitHubClient
from backend.infra.postgres import get_db_connection
from backend.interface.dependencies import (
    get_assign_stakeholder_use_case,
    get_create_data_contract_use_case,
    get_data_contract_repository,
    get_delete_data_contract_use_case,
    get_domain_repository,
    get_get_contract_version_yaml_use_case,
    get_get_data_contract_use_case,
    get_github_client,
    get_list_contract_versions_use_case,
    get_list_data_contracts_use_case,
    get_remove_stakeholder_use_case,
    get_stakeholder_repository,
    get_update_data_contract_use_case,
)
from backend.interface.permissions import (
    domain_role,
    domain_roles,
    require_roles,
)
from backend.interface.schemas.data_contract import (
    ContractPermissionsModel,
    ContractStatusChangeModel,
    ContractVersionResponseModel,
    DataContractCreateModel,
    DataContractResponseModel,
    DataContractUpdateModel,
)
from backend.interface.schemas.stakeholder import (
    StakeholderAssignModel,
    StakeholderResponseModel,
    StakeholderViewModel,
)
from backend.interface.security import get_current_user
from backend.use_cases.data_contract.create import CreateDataContractUseCase
from backend.use_cases.data_contract.delete import DeleteDataContractUseCase
from backend.use_cases.data_contract.get import GetDataContractUseCase
from backend.use_cases.data_contract.get_version_yaml import (
    GetContractVersionYamlUseCase,
)
from backend.use_cases.data_contract.list import ListDataContractsUseCase
from backend.use_cases.data_contract.list_versions import ListContractVersionsUseCase
from backend.use_cases.data_contract.sync_from_github import SyncFromGitHubUseCase
from backend.use_cases.data_contract.titles import ContractTitleTaken
from backend.use_cases.data_contract.update import UpdateDataContractUseCase
from backend.use_cases.data_contract.yaml_builder import assemble_yaml
from backend.use_cases.stakeholder.assign import AssignStakeholderUseCase
from backend.use_cases.stakeholder.remove import RemoveStakeholderUseCase

logger = logging.getLogger(__name__)

router = APIRouter()

_admin_only = require_roles(UserRole.PLATFORM_ADMIN)

_CANNOT_CREATE = "Only Owners and Stewards of the domain can create contracts"
_CANNOT_EDIT = "Only Owners and Stewards of its domain can change this contract"
_CANNOT_BRING_IN = (
    "Only an Owner of that domain or a platform admin can bring a published"
    " contract into it"
)
_CANNOT_DELETE = (
    "Only an Owner of its domain or a platform admin can delete this contract"
)


async def _push_to_github(
    github: GitHubClient | None, contract: DataContract, action: str
) -> None:
    if github is None:
        return
    try:
        path = github.contract_path(contract.domain, contract.title)
        await github.push(path, assemble_yaml(contract), f"{action}: {contract.title}")
    except Exception as exc:
        logger.warning(
            "GitHub push failed for contract %s: %s", contract.id, exc, exc_info=True
        )


DRAFT_UNREADABLE = (
    "This contract is a draft. Only its domain and invited reviewers can read it."
)


async def _actor_in(domain_id: uuid.UUID, user: User, db) -> ContractActor:
    """The caller as the access rules see them in one domain."""
    if user.role == UserRole.PLATFORM_ADMIN:
        return ContractActor(is_admin=True, role=None)
    return ContractActor(is_admin=False, role=await domain_role(user.id, domain_id, db))


async def _actor(
    contract: DataContract, user: User, db, stakeholder_repo
) -> ContractActor:
    """The caller as the access rules see them for `contract`. The stakeholder row
    is read only for a draft the caller cannot read otherwise."""
    actor = await _actor_in(contract.domain_id, user, db)
    if not can_read(contract.status, actor):
        invited = await stakeholder_repo.is_stakeholder(contract.id, user.id)
        actor = replace(actor, is_stakeholder=invited)
    return actor


async def _readable_contract(
    contract_id: uuid.UUID,
    user: User,
    get_use_case: GetDataContractUseCase,
    stakeholder_repo,
    db,
) -> tuple[DataContract, ContractActor]:
    """The contract, when the caller may read it, in any representation.

    Every endpoint returning contract detail goes through here, so the JSON,
    the YAML and the version history never disagree on who may read them.
    """
    contract = await get_use_case.execute(contract_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Data contract not found")
    actor = await _actor(contract, user, db, stakeholder_repo)
    if not can_read(contract.status, actor):
        raise HTTPException(status_code=403, detail=DRAFT_UNREADABLE)
    return contract, actor


def _plain(value: Any) -> Any:
    """A request value as the use cases take it: models and rows become dicts."""
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _content(body: BaseModel) -> dict[str, Any]:
    """The contract values a request sends. None is "not sent": the stored value
    stays, while an empty list clears that section."""
    return {name: _plain(value) for name, value in body if value is not None}


async def _readable(
    contracts: list[DataContract], user: User, db, stakeholder_repo
) -> list[DataContract]:
    """The contracts of `contracts` the caller may read, in order.

    At most two queries whatever the list size, and none when every contract is
    published or the caller is an admin.
    """
    drafts = [c for c in contracts if c.status not in PUBLISHED_STATUSES]
    if not drafts or user.role == UserRole.PLATFORM_ADMIN:
        return contracts
    roles = await domain_roles(user.id, db)
    invited = await stakeholder_repo.contract_ids_of(user.id)
    return [
        c
        for c in contracts
        if can_read(
            c.status,
            ContractActor(False, roles.get(c.domain_id), c.id in invited),
        )
    ]


def _permissions(status: str, actor: ContractActor) -> ContractPermissionsModel:
    return ContractPermissionsModel(
        edit=can_edit(status, actor),
        delete=can_delete(actor),
        transitions=allowed_transitions(status, actor),
        manage_stakeholders=can_manage_stakeholders(status, actor),
    )


def _to_response(
    contract: DataContract, actor: ContractActor | None = None
) -> DataContractResponseModel:
    return DataContractResponseModel(
        id=contract.id,
        title=contract.title,
        version=contract.version,
        owner=contract.owner,
        domain=contract.domain,
        tier=contract.tier,
        status=contract.status,
        models=contract.models,
        servicelevels=contract.servicelevels,
        description=contract.description,
        team_members=contract.team_members,
        support=contract.support,
        servers=contract.servers,
        domain_id=contract.domain_id,
        created_at=contract.created_at,
        updated_at=contract.updated_at,
        permissions=_permissions(contract.status, actor) if actor else None,
    )


def _stakeholder_to_response(s: ContractStakeholder) -> StakeholderResponseModel:
    return StakeholderResponseModel(
        contract_id=s.contract_id,
        user_id=s.user_id,
        assigned_by=s.assigned_by,
        assigned_at=s.assigned_at,
    )


@router.post(
    "/data-contracts", response_model=DataContractResponseModel, status_code=201
)
async def create_data_contract(
    body: DataContractCreateModel,
    use_case: CreateDataContractUseCase = Depends(get_create_data_contract_use_case),
    current_user: User = Depends(get_current_user),
    github: GitHubClient | None = Depends(get_github_client),
    db=Depends(get_db_connection),
):
    if not can_write(await _actor_in(body.domain_id, current_user, db)):
        raise HTTPException(status_code=403, detail=_CANNOT_CREATE)
    try:
        contract = await use_case.execute(**_content(body), created_by=current_user.id)
    except ContractTitleTaken as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await _push_to_github(github, contract, "Add contract")
    return _to_response(contract)


@router.get("/data-contracts", response_model=List[DataContractResponseModel])
async def list_data_contracts(
    use_case: ListDataContractsUseCase = Depends(get_list_data_contracts_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    contracts = await use_case.execute()
    readable = await _readable(contracts, current_user, db, stakeholder_repo)
    return [_to_response(c) for c in readable]


@router.get("/data-contracts/{contract_id}/yaml", response_class=PlainTextResponse)
async def get_data_contract_yaml(
    contract_id: uuid.UUID,
    use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    contract, _ = await _readable_contract(
        contract_id, current_user, use_case, stakeholder_repo, db
    )
    return PlainTextResponse(assemble_yaml(contract), media_type="text/plain")


@router.get(
    "/data-contracts/{contract_id}/versions",
    response_model=list[ContractVersionResponseModel],
)
async def list_data_contract_versions(
    contract_id: uuid.UUID,
    use_case: ListContractVersionsUseCase = Depends(
        get_list_contract_versions_use_case
    ),
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    await _readable_contract(
        contract_id, current_user, get_use_case, stakeholder_repo, db
    )
    versions = await use_case.execute(contract_id)
    if versions is None:
        raise HTTPException(status_code=404, detail="Data contract not found")
    return [
        ContractVersionResponseModel(
            version=v.version, created_by=v.created_by, created_at=v.created_at
        )
        for v in versions
    ]


@router.get(
    "/data-contracts/{contract_id}/versions/{version}/yaml",
    response_class=PlainTextResponse,
)
async def get_data_contract_version_yaml(
    contract_id: uuid.UUID,
    version: str,
    use_case: GetContractVersionYamlUseCase = Depends(
        get_get_contract_version_yaml_use_case
    ),
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    await _readable_contract(
        contract_id, current_user, get_use_case, stakeholder_repo, db
    )
    content = await use_case.execute(contract_id, version)
    if content is None:
        raise HTTPException(status_code=404, detail="Contract version not found")
    # The stored snapshot, untouched: history must not depend on today's mapper.
    return PlainTextResponse(content, media_type="text/plain")


@router.get("/data-contracts/{contract_id}", response_model=DataContractResponseModel)
async def get_data_contract(
    contract_id: uuid.UUID,
    use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    contract, actor = await _readable_contract(
        contract_id, current_user, use_case, stakeholder_repo, db
    )
    return _to_response(contract, actor)


async def _ensure_may_update(
    contract_id: uuid.UUID,
    body: DataContractUpdateModel,
    user: User,
    get_use_case: GetDataContractUseCase,
    db,
) -> str:
    """The role in the contract's domain and, when the change moves it, in the
    domain it goes to: a contract arriving there is as good as created there, or as
    approved there when it is published. Returns the status this was decided from."""
    contract = await get_use_case.execute(contract_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Data contract not found")
    if not can_write(await _actor_in(contract.domain_id, user, db)):
        raise HTTPException(status_code=403, detail=_CANNOT_EDIT)
    moves = body.domain_id not in (None, contract.domain_id)
    if moves and not can_receive(
        contract.status, await _actor_in(body.domain_id, user, db)
    ):
        published = contract.status in PUBLISHED_STATUSES
        raise HTTPException(
            status_code=403, detail=_CANNOT_BRING_IN if published else _CANNOT_CREATE
        )
    return contract.status


@router.put("/data-contracts/{contract_id}", response_model=DataContractResponseModel)
async def update_data_contract(
    contract_id: uuid.UUID,
    body: DataContractUpdateModel,
    use_case: UpdateDataContractUseCase = Depends(get_update_data_contract_use_case),
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    current_user: User = Depends(get_current_user),
    github: GitHubClient | None = Depends(get_github_client),
    db=Depends(get_db_connection),
):
    decided_from = None
    if current_user.role != UserRole.PLATFORM_ADMIN:
        decided_from = await _ensure_may_update(
            contract_id, body, current_user, get_use_case, db
        )
    try:
        # Only the sent values: the use case merges them into the row it locks,
        # so a concurrent update is never overwritten with stale values.
        result = await use_case.execute(
            contract_id=contract_id,
            changes=_content(body),
            created_by=current_user.id,
            expected_status=decided_from,
        )
    except (ContractEvolutionError, ContractTitleTaken) as e:
        # A rejected change never reaches GitHub: the push below is skipped.
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if result is None:
        raise HTTPException(status_code=404, detail="Data contract not found")
    previous, contract = result
    await _push_to_github(github, contract, "Update contract")
    if github:
        old_path = github.contract_path(previous.domain, previous.title)
        new_path = github.contract_path(contract.domain, contract.title)
        if old_path != new_path:
            try:
                await github.delete(
                    old_path,
                    f"Remove stale contract file: {previous.title}",
                )
            except Exception as exc:
                logger.warning(
                    "GitHub delete of old path failed for contract %s: %s",
                    contract_id,
                    exc,
                    exc_info=True,
                )
    return _to_response(contract)


@router.post(
    "/data-contracts/{contract_id}/status", response_model=DataContractResponseModel
)
async def change_data_contract_status(
    contract_id: uuid.UUID,
    body: ContractStatusChangeModel,
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    use_case: UpdateDataContractUseCase = Depends(get_update_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    github: GitHubClient | None = Depends(get_github_client),
    db=Depends(get_db_connection),
):
    """Submit, withdraw, approve, send back, deprecate, reactivate or retire."""
    contract = await get_use_case.execute(contract_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Data contract not found")
    actor = await _actor(contract, current_user, db, stakeholder_repo)
    try:
        check_transition(contract.status, body.status, actor)
    except TransitionRefused as e:
        raise HTTPException(status_code=403 if e.forbidden else 409, detail=str(e))
    try:
        result = await use_case.execute(
            contract_id=contract_id,
            changes={"status": body.status},
            created_by=current_user.id,
            expected_status=contract.status,
        )
    except ContractEvolutionError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if result is None:
        raise HTTPException(status_code=404, detail="Data contract not found")
    moved = result.current
    await _push_to_github(github, moved, "Update contract")
    return _to_response(moved, actor)


@router.delete("/data-contracts/{contract_id}", status_code=204)
async def delete_data_contract(
    contract_id: uuid.UUID,
    use_case: DeleteDataContractUseCase = Depends(get_delete_data_contract_use_case),
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    current_user: User = Depends(get_current_user),
    github: GitHubClient | None = Depends(get_github_client),
    db=Depends(get_db_connection),
):
    contract = await get_use_case.execute(contract_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Data contract not found")
    if not can_delete(await _actor_in(contract.domain_id, current_user, db)):
        raise HTTPException(status_code=403, detail=_CANNOT_DELETE)
    try:
        deleted = await use_case.execute(contract_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail="Data contract not found")
    if github:
        try:
            path = github.contract_path(contract.domain, contract.title)
            await github.delete(path, f"Remove contract: {contract.title}")
        except Exception as exc:
            logger.warning("GitHub delete failed for contract %s: %s", contract_id, exc)


@router.post("/data-contracts/sync")
async def sync_data_contracts_from_github(
    github: GitHubClient | None = Depends(get_github_client),
    repo=Depends(get_data_contract_repository),
    domain_repo=Depends(get_domain_repository),
    current_user: User = Depends(_admin_only),
):
    if github is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "GitHub integration not configured (no GitHub App or GITHUB_TOKEN)"
            ),
        )
    use_case = SyncFromGitHubUseCase(
        repository=repo, github=github, domain_repo=domain_repo
    )
    try:
        return await use_case.execute(created_by=current_user.id)
    except (RuntimeError, httpx.HTTPError) as exc:
        # A dead token or a renamed repository must not look like an empty sync.
        raise HTTPException(
            status_code=502,
            detail=f"Could not read the contracts repository: {exc}",
        ) from exc


PUBLISHED_STAKEHOLDERS = "Published contracts are readable by everyone."


async def _stakeholders_editable(
    contract_id: uuid.UUID,
    user: User,
    get_use_case: GetDataContractUseCase,
    stakeholder_repo,
    db,
) -> None:
    """Refuse a change to who reviews a contract unless the caller may make it."""
    contract = await get_use_case.execute(contract_id)
    if not contract:
        raise HTTPException(status_code=404, detail="Data contract not found")
    if contract.status in PUBLISHED_STATUSES:
        raise HTTPException(status_code=409, detail=PUBLISHED_STAKEHOLDERS)
    actor = await _actor(contract, user, db, stakeholder_repo)
    if not can_manage_stakeholders(contract.status, actor):
        raise HTTPException(status_code=403, detail="Insufficient permissions")


@router.get(
    "/data-contracts/{contract_id}/stakeholders",
    response_model=list[StakeholderViewModel],
)
async def list_stakeholders(
    contract_id: uuid.UUID,
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    await _readable_contract(
        contract_id, current_user, get_use_case, stakeholder_repo, db
    )
    rows = await stakeholder_repo.list_for_contract(contract_id)
    return [StakeholderViewModel(**vars(row)) for row in rows]


@router.post(
    "/data-contracts/{contract_id}/stakeholders",
    response_model=StakeholderResponseModel,
    status_code=201,
)
async def assign_stakeholder(
    contract_id: uuid.UUID,
    body: StakeholderAssignModel,
    use_case: AssignStakeholderUseCase = Depends(get_assign_stakeholder_use_case),
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    await _stakeholders_editable(
        contract_id, current_user, get_use_case, stakeholder_repo, db
    )
    stakeholder = await use_case.execute(
        contract_id=contract_id, user_id=body.user_id, assigned_by=current_user.id
    )
    return _stakeholder_to_response(stakeholder)


@router.delete("/data-contracts/{contract_id}/stakeholders/{user_id}", status_code=204)
async def remove_stakeholder(
    contract_id: uuid.UUID,
    user_id: uuid.UUID,
    use_case: RemoveStakeholderUseCase = Depends(get_remove_stakeholder_use_case),
    get_use_case: GetDataContractUseCase = Depends(get_get_data_contract_use_case),
    stakeholder_repo=Depends(get_stakeholder_repository),
    current_user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    await _stakeholders_editable(
        contract_id, current_user, get_use_case, stakeholder_repo, db
    )
    await use_case.execute(contract_id=contract_id, user_id=user_id)
