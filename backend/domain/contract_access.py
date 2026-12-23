"""Who may read a data contract, change it, and move its status.

Three layers: readers (everyone reads a published contract), writers (the domain's
Stewards and Owners write and submit) and Owners (who approve, deprecate and
retire). What counts is the caller's role in the contract's domain.
The router gathers the facts about the caller; every rule lives here.
"""

from dataclasses import dataclass

from backend.domain.value_objects.domain_role import DomainRole

PUBLISHED_STATUSES = frozenset({"active", "deprecated", "retired"})

_EDITABLE_STATUSES = frozenset({"draft", "active", "deprecated"})

_WRITERS = frozenset({DomainRole.OWNER, DomainRole.STEWARD})
_OWNERS = frozenset({DomainRole.OWNER})

# (from, to) -> who may make the move besides a Platform Admin. Listed in the
# order the page offers them. Nothing leads from a published status back to
# draft or in_review: a reader never loses a contract they already read.
_TRANSITIONS: dict[tuple[str, str], frozenset[DomainRole]] = {
    ("draft", "in_review"): _WRITERS,
    ("in_review", "draft"): _WRITERS,
    ("in_review", "active"): _OWNERS,
    ("active", "deprecated"): _OWNERS,
    ("active", "retired"): _OWNERS,
    ("deprecated", "active"): _OWNERS,
    ("deprecated", "retired"): _OWNERS,
}


@dataclass(frozen=True)
class ContractActor:
    """The caller, as the rules see them for one contract."""

    is_admin: bool
    role: DomainRole | None  # in the contract's domain; None outside it
    is_stakeholder: bool = False


class TransitionRefused(Exception):
    """A status move the caller may not make.

    `forbidden` is True when the move exists but this caller may not make it,
    False when no one may (the pair is not in the table).
    """

    def __init__(self, message: str, *, forbidden: bool):
        super().__init__(message)
        self.forbidden = forbidden


def _may(actor: ContractActor, who: frozenset[DomainRole]) -> bool:
    return actor.is_admin or actor.role in who


def can_write(actor: ContractActor) -> bool:
    """Create contracts in the domain, and change them where their status allows."""
    return _may(actor, _WRITERS)


def can_receive(status: str, actor: ContractActor) -> bool:
    """Bring a contract in from another domain, `actor` being the caller in the domain
    it goes to. A published one arrives approved, so it takes who approves there."""
    return _may(actor, _OWNERS if status in PUBLISHED_STATUSES else _WRITERS)


def can_read(status: str, actor: ContractActor) -> bool:
    if status in PUBLISHED_STATUSES:
        return True
    return can_write(actor) or actor.is_stakeholder


def can_edit(status: str, actor: ContractActor) -> bool:
    return status in _EDITABLE_STATUSES and can_write(actor)


def can_delete(actor: ContractActor) -> bool:
    return _may(actor, _OWNERS)


def can_manage_stakeholders(status: str, actor: ContractActor) -> bool:
    return status not in PUBLISHED_STATUSES and can_write(actor)


def allowed_transitions(status: str, actor: ContractActor) -> list[str]:
    return [
        target
        for (current, target), who in _TRANSITIONS.items()
        if current == status and _may(actor, who)
    ]


def check_transition(current: str, target: str, actor: ContractActor) -> None:
    who = _TRANSITIONS.get((current, target))
    if who is None:
        raise TransitionRefused(
            f"A {current} contract cannot move to {target}.", forbidden=False
        )
    if not _may(actor, who):
        raise TransitionRefused(
            f"You cannot move this contract from {current} to {target}.",
            forbidden=True,
        )
