import uuid
from typing import Callable

from fastapi import Depends, HTTPException

from backend.domain.domain_access import can_change_products, can_delete_products
from backend.domain.entities.user import User
from backend.domain.value_objects.domain_role import DomainRole
from backend.domain.value_objects.user_role import UserRole
from backend.interface.security import get_current_user


def require_roles(*roles: UserRole) -> Callable:
    async def dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user

    return dependency


async def member_domain_ids(user_id: uuid.UUID, db) -> set[uuid.UUID]:
    """Every domain the user is a member of, in one query."""
    rows = await db.fetch(
        "SELECT domain_id FROM catalog.domain_members WHERE user_id = $1;",
        user_id,
    )
    return {row["domain_id"] for row in rows}


async def domain_roles(user_id: uuid.UUID, db) -> dict[uuid.UUID, DomainRole]:
    """The user's role in each of their domains, in one query."""
    rows = await db.fetch(
        "SELECT domain_id, role FROM catalog.domain_members WHERE user_id = $1;",
        user_id,
    )
    return {row["domain_id"]: DomainRole(row["role"]) for row in rows}


async def domain_role(
    user_id: uuid.UUID, domain_id: uuid.UUID, db
) -> DomainRole | None:
    """The user's role in one domain; None outside it."""
    role = await db.fetchval(
        """
        SELECT role FROM catalog.domain_members
        WHERE user_id = $1 AND domain_id = $2;
        """,
        user_id,
        domain_id,
    )
    return DomainRole(role) if role else None


# What each rule on a domain's products answers when it refuses.
_PRODUCT_REFUSALS = {
    can_change_products: "Only Owners and Stewards of its domain can change a product",
    can_delete_products: (
        "Only an Owner of its domain or a platform admin can delete a product"
    ),
}


async def ensure_may_change_product(
    user: User, db, domain_ids: set[uuid.UUID], rule=can_change_products
) -> None:
    """403 unless `rule` holds in every domain of `domain_ids`: a product that
    moves is changed in the domain it leaves and in the one it goes to."""
    if user.role == UserRole.PLATFORM_ADMIN:
        return
    roles = await domain_roles(user.id, db)
    if not all(rule(False, roles.get(domain_id)) for domain_id in domain_ids):
        raise HTTPException(status_code=403, detail=_PRODUCT_REFUSALS[rule])
