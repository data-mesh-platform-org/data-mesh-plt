import uuid

from fastapi import HTTPException

from backend.domain.domain_access import leaves_no_owner
from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.domain.value_objects.domain_role import DomainRole


async def ensure_keeps_an_owner(
    repository: IDomainRepository,
    domain_id: uuid.UUID,
    user_id: uuid.UUID,
    role: DomainRole | None,
) -> None:
    """409 when giving the person `role`, or None to remove them, would leave the
    domain with no Owner. Runs in the transaction that makes the change: the roles
    stay locked until it ends, so two Owners cannot both step down at once."""
    roles = await repository.lock_roles(domain_id) or {}
    if leaves_no_owner(roles, user_id, role):
        raise HTTPException(
            status_code=409,
            detail="This is the domain's only Owner. Name another one first.",
        )
