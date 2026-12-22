import uuid
from typing import Callable

from fastapi import Depends, HTTPException

from backend.domain.entities.domain import Domain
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


def may_manage_members(user: User, domain: Domain) -> bool:
    """Admins, the domain's registered owner whatever their platform role, and
    the Data Owners who are members of it."""
    if user.role == UserRole.PLATFORM_ADMIN or domain.owner_id == user.id:
        return True
    return user.role == UserRole.DATA_OWNER and any(
        m.user_id == user.id for m in domain.members
    )


# A product belongs to its domain: the domain's owners and stewards create and edit
# it, and only its owners delete it, as for the domain's contracts. Consumers read.
PRODUCT_EDITORS = frozenset({UserRole.DATA_OWNER, UserRole.DATA_STEWARD})
PRODUCT_DELETERS = frozenset({UserRole.DATA_OWNER})
_PRODUCT_REFUSALS = {
    PRODUCT_EDITORS: (
        "Only Data Owners and Data Stewards of its domain can change a product"
    ),
    PRODUCT_DELETERS: (
        "Only a Data Owner of the product's domain or an admin can delete it"
    ),
}


async def ensure_may_change_product(
    user: User, db, domain_ids: set[uuid.UUID], roles=PRODUCT_EDITORS
) -> None:
    """403 unless the caller is an admin, or holds one of `roles` and is a member
    of every domain in `domain_ids` (a moved product's old and new domains)."""
    if user.role == UserRole.PLATFORM_ADMIN:
        return
    if user.role not in roles:
        raise HTTPException(status_code=403, detail=_PRODUCT_REFUSALS[roles])
    if not domain_ids <= await member_domain_ids(user.id, db):
        raise HTTPException(
            status_code=403, detail="Not a member of this product's domain"
        )
