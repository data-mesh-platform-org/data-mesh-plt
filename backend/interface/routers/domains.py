import logging
import uuid
from datetime import UTC, datetime
from typing import List

from fastapi import APIRouter, Depends, HTTPException

from backend.domain.domain_access import can_edit_domain, can_manage_members
from backend.domain.domain_identity import dev_client_id, identity_status
from backend.domain.entities.domain import Domain, DomainMember
from backend.domain.entities.user import User
from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.domain.value_objects.user_role import UserRole
from backend.infra.config import IDENTITY_WORKFLOW_FILE, IDENTITY_WORKFLOW_REPO
from backend.infra.github_client import GitHubClient
from backend.interface.access_hooks import (
    after_membership_change,
    end_access_of_domain,
)
from backend.interface.dependencies import (
    get_access_request_repository,
    get_add_domain_member_use_case,
    get_create_domain_use_case,
    get_data_contract_repository,
    get_data_product_repository,
    get_delete_domain_use_case,
    get_domain_repository,
    get_github_client,
    get_list_domains_use_case,
    get_reconcile_access,
    get_remove_domain_member_use_case,
    get_update_domain_member_use_case,
    get_update_domain_use_case,
)
from backend.interface.permissions import require_roles
from backend.interface.schemas.domain import (
    DomainAddMemberModel,
    DomainCreateModel,
    DomainMemberResponse,
    DomainUpdateMemberModel,
    DomainUpdateModel,
    DomainWithMembersResponse,
)
from backend.interface.security import get_current_user
from backend.use_cases.data_access.reconcile import ReconcileAccess
from backend.use_cases.domain.add_member import AddDomainMemberUseCase
from backend.use_cases.domain.create import CreateDomainUseCase
from backend.use_cases.domain.delete import DeleteDomainUseCase
from backend.use_cases.domain.list import ListDomainsUseCase
from backend.use_cases.domain.names import DomainNameTaken
from backend.use_cases.domain.remove_member import RemoveDomainMemberUseCase
from backend.use_cases.domain.update import UpdateDomainUseCase
from backend.use_cases.domain.update_member import UpdateDomainMemberUseCase

logger = logging.getLogger(__name__)
router = APIRouter()

_admin_only = require_roles(UserRole.PLATFORM_ADMIN)


async def _member_manager(
    domain_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    repo: IDomainRepository = Depends(get_domain_repository),
) -> User:
    if current_user.role == UserRole.PLATFORM_ADMIN:
        return current_user
    domain = await repo.get_by_id(domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    if not can_manage_members(False, domain.role_of(current_user.id)):
        raise HTTPException(
            status_code=403,
            detail="Only the domain's Owners or a platform admin can change its"
            " members",
        )
    return current_user


def _domain_to_response(domain: Domain) -> DomainWithMembersResponse:
    status = identity_status(
        domain.databricks_identity, domain.identity_requested_at, datetime.now(UTC)
    )
    return DomainWithMembersResponse(
        id=domain.id,
        name=domain.name,
        description=domain.description,
        members=[
            DomainMemberResponse(
                user_id=m.user_id,
                username=m.username,
                role=m.role,
            )
            for m in domain.members
        ],
        contract_count=domain.contract_count,
        created_at=domain.created_at,
        updated_at=domain.updated_at,
        identity_status=status,
        databricks_client_id=dev_client_id(domain.databricks_identity),
        schema_name=domain.schema_name,
    )


def _member_to_response(member: DomainMember) -> DomainMemberResponse:
    return DomainMemberResponse(
        user_id=member.user_id,
        username=member.username,
        role=member.role,
    )


@router.get("/domains", response_model=List[DomainWithMembersResponse])
async def list_domains(
    use_case: ListDomainsUseCase = Depends(get_list_domains_use_case),
    _: User = Depends(get_current_user),
):
    domains = await use_case.execute()
    return [_domain_to_response(d) for d in domains]


def _refused_name(error: ValueError) -> HTTPException:
    status = 409 if isinstance(error, DomainNameTaken) else 400
    return HTTPException(status_code=status, detail=str(error))


async def _request_identity(
    repo: IDomainRepository, github: GitHubClient, domain: Domain
) -> None:
    """Mark the request first, so a lost dispatch still turns into "failed"
    after an hour, then start the workflow."""
    now = datetime.now(UTC)
    await repo.mark_identity_requested(domain.id, now)
    domain.identity_requested_at = now
    await github.dispatch_workflow(IDENTITY_WORKFLOW_REPO, IDENTITY_WORKFLOW_FILE)


@router.post("/domains", response_model=DomainWithMembersResponse, status_code=201)
async def create_domain(
    body: DomainCreateModel,
    use_case: CreateDomainUseCase = Depends(get_create_domain_use_case),
    github: GitHubClient | None = Depends(get_github_client),
    _: User = Depends(_admin_only),
):
    try:
        domain = await use_case.execute(
            name=body.name,
            description=body.description,
            owner_id=body.owner_id,
        )
    except ValueError as e:
        raise _refused_name(e) from None
    if github is not None:
        # The domain exists either way; its identity state shows what happened.
        try:
            await _request_identity(use_case.repository, github, domain)
        except Exception as exc:
            logger.warning(
                "Could not start the identity workflow for domain %s: %s",
                domain.id,
                exc,
            )
    return _domain_to_response(domain)


@router.post("/domains/{domain_id}/identity/retry", status_code=202)
async def retry_domain_identity(
    domain_id: uuid.UUID,
    repo: IDomainRepository = Depends(get_domain_repository),
    github: GitHubClient | None = Depends(get_github_client),
    _: User = Depends(_admin_only),
):
    if github is None:
        raise HTTPException(status_code=503, detail="GitHub is not configured")
    domain = await repo.get_by_id(domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    try:
        await _request_identity(repo, github, domain)
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Could not start the identity workflow: {exc}"
        ) from exc
    return {"status": "dispatched"}


@router.put("/domains/{domain_id}", response_model=DomainWithMembersResponse)
async def update_domain(
    domain_id: uuid.UUID,
    body: DomainUpdateModel,
    use_case: UpdateDomainUseCase = Depends(get_update_domain_use_case),
    contract_repo=Depends(get_data_contract_repository),
    github: GitHubClient | None = Depends(get_github_client),
    current_user: User = Depends(get_current_user),
):
    from backend.use_cases.data_contract.yaml_builder import assemble_yaml

    existing = await use_case.repository.get_by_id(domain_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Domain not found")

    is_admin = current_user.role == UserRole.PLATFORM_ADMIN
    if not can_edit_domain(is_admin, existing.role_of(current_user.id)):
        raise HTTPException(
            status_code=403,
            detail="Only the domain's Owners or a platform admin can edit it",
        )

    old_name = existing.name

    try:
        domain = await use_case.execute(
            domain_id=domain_id,
            name=body.name,
            description=body.description,
        )
    except ValueError as e:
        raise _refused_name(e) from None
    if not domain:
        raise HTTPException(status_code=404, detail="Domain not found")

    new_name = domain.name
    # DB rename is already committed above via use_case.execute.
    # The joined `contract.domain` will now return new_name — use old_name
    # (captured before the rename) to compute the old GitHub path.
    if body.name and old_name != new_name and github:
        contracts = await contract_repo.list_by_domain_id(domain_id)
        for contract in contracts:
            old_path = github.contract_path(old_name, contract.title)
            new_path = github.contract_path(new_name, contract.title)
            if old_path == new_path:
                continue
            try:
                await github.push(
                    new_path,
                    assemble_yaml(contract),
                    f"Move contract on domain rename: {contract.title}",
                )
                await github.delete(
                    old_path,
                    f"Remove stale path after domain rename: {contract.title}",
                )
            except Exception as exc:
                logger.warning(
                    "GitHub move failed for contract %s on domain rename: %s",
                    contract.id,
                    exc,
                    exc_info=True,
                )

    return _domain_to_response(domain)


@router.delete("/domains/{domain_id}", status_code=204)
async def delete_domain(
    domain_id: uuid.UUID,
    use_case: DeleteDomainUseCase = Depends(get_delete_domain_use_case),
    user: User = Depends(_admin_only),
    github: GitHubClient | None = Depends(get_github_client),
    domains: IDomainRepository = Depends(get_domain_repository),
    requests=Depends(get_access_request_repository),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    products=Depends(get_data_product_repository),
):
    await end_access_of_domain(domain_id, domains, products, requests, reconcile)
    try:
        deleted = await use_case.execute(domain_id, user.id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if not deleted:
        raise HTTPException(status_code=404, detail="Domain not found")
    if github is not None:
        # The deletion is recorded, so the workflow's daily run retries this.
        try:
            await github.dispatch_workflow(
                IDENTITY_WORKFLOW_REPO, IDENTITY_WORKFLOW_FILE
            )
        except Exception as exc:
            logger.warning(
                "Could not start the identity workflow for deleted domain %s: %s",
                domain_id,
                exc,
            )


@router.post(
    "/domains/{domain_id}/members",
    response_model=DomainMemberResponse,
    status_code=201,
)
async def add_domain_member(
    domain_id: uuid.UUID,
    body: DomainAddMemberModel,
    use_case: AddDomainMemberUseCase = Depends(get_add_domain_member_use_case),
    _: User = Depends(_member_manager),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    products=Depends(get_data_product_repository),
):
    member = await use_case.execute(
        domain_id=domain_id,
        user_id=body.user_id,
        role=body.role,
    )
    # Members read every port of their domain's products.
    await after_membership_change(domain_id, products, reconcile)
    return _member_to_response(member)


@router.patch(
    "/domains/{domain_id}/members/{user_id}", response_model=DomainMemberResponse
)
async def update_domain_member(
    domain_id: uuid.UUID,
    user_id: uuid.UUID,
    body: DomainUpdateMemberModel,
    use_case: UpdateDomainMemberUseCase = Depends(get_update_domain_member_use_case),
    _: User = Depends(_member_manager),
):
    member = await use_case.execute(
        domain_id=domain_id,
        user_id=user_id,
        role=body.role,
    )
    return _member_to_response(member)


@router.delete("/domains/{domain_id}/members/{user_id}", status_code=204)
async def remove_domain_member(
    domain_id: uuid.UUID,
    user_id: uuid.UUID,
    use_case: RemoveDomainMemberUseCase = Depends(get_remove_domain_member_use_case),
    _: User = Depends(_member_manager),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    products=Depends(get_data_product_repository),
):
    await use_case.execute(domain_id=domain_id, user_id=user_id)
    await after_membership_change(domain_id, products, reconcile)
