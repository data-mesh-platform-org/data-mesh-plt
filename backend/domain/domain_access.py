"""Who changes a domain: its details, its members and its products.

What counts is the caller's role in that domain; a Platform Admin does it all.
"""

from backend.domain.value_objects.domain_role import DomainRole

_EDITORS = frozenset({DomainRole.OWNER, DomainRole.STEWARD})


def can_change_products(is_admin: bool, role: DomainRole | None) -> bool:
    """Create and edit the domain's products, and create their repositories."""
    return is_admin or role in _EDITORS


def can_delete_products(is_admin: bool, role: DomainRole | None) -> bool:
    return is_admin or role is DomainRole.OWNER


def can_manage_members(is_admin: bool, role: DomainRole | None) -> bool:
    return is_admin or role is DomainRole.OWNER


def can_edit_domain(is_admin: bool, role: DomainRole | None) -> bool:
    return is_admin or role is DomainRole.OWNER
