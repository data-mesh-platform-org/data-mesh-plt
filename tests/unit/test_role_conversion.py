"""What each person could do before roles were kept per domain, against what the
rules give them after the migration converted their membership. Nobody loses
anything; the only gains are the ones listed here."""

from itertools import product

import pytest

from backend.domain.contract_access import (
    ContractActor,
    allowed_transitions,
    can_delete,
    can_edit,
    can_manage_stakeholders,
    can_read,
    can_write,
)
from backend.domain.value_objects.domain_role import DomainRole

ADMIN = "PLATFORM_ADMIN"
PLATFORM_ROLES = (ADMIN, "DATA_OWNER", "DATA_STEWARD", "DATA_CONSUMER")

# What each platform role could do as a member of the domain, before.
BEFORE = {
    "DATA_OWNER": {"create", "read_draft", "withdraw", "approve", "deprecate", "delete"},
    "DATA_STEWARD": {
        "create",
        "read_draft",
        "edit_draft",
        "edit_published",
        "submit",
        "withdraw",
        "invite",
    },
    "DATA_CONSUMER": set(),
}
# The only differences allowed.
OWNERS_GAIN = {"edit_draft", "edit_published", "submit", "invite"}


def _converted(role: str, member: bool, registered: bool) -> DomainRole | None:
    """The role the migration gives, as its own test checks on a database."""
    if registered:
        return DomainRole.OWNER
    if not member:
        return None
    return {"DATA_OWNER": DomainRole.OWNER, "DATA_STEWARD": DomainRole.STEWARD}.get(
        role, DomainRole.MEMBER
    )


def _contract_actions(is_admin: bool, role: DomainRole | None) -> set[str]:
    actor = ContractActor(is_admin, role)
    moves = {
        "submit": ("draft", "in_review"),
        "withdraw": ("in_review", "draft"),
        "approve": ("in_review", "active"),
        "deprecate": ("active", "deprecated"),
    }
    allowed = {
        "create": can_write(actor),
        "read_draft": can_read("draft", actor),
        "edit_draft": can_edit("draft", actor),
        "edit_published": can_edit("active", actor),
        "delete": can_delete(actor),
        "invite": can_manage_stakeholders("draft", actor),
    } | {
        action: target in allowed_transitions(current, actor)
        for action, (current, target) in moves.items()
    }
    return {action for action, may in allowed.items() if may}


@pytest.mark.parametrize(
    ("role", "member", "registered"),
    product(PLATFORM_ROLES, (True, False), (True, False)),
)
def test_contracts_after_the_conversion(role, member, registered):
    after = _contract_actions(role == ADMIN, _converted(role, member, registered))
    owners = BEFORE["DATA_OWNER"] | OWNERS_GAIN
    if role == ADMIN or registered:
        assert after == owners
    elif not member:
        assert after == set()
    else:
        gained = OWNERS_GAIN if role == "DATA_OWNER" else set()
        assert after == BEFORE[role] | gained


@pytest.mark.parametrize("role", list(BEFORE))
def test_an_owner_does_all_that_any_member_could(role):
    """A registered owner may have been any of them, and becomes an Owner."""
    assert BEFORE[role] <= _contract_actions(False, DomainRole.OWNER)
