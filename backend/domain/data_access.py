"""Who may request read access to an output port, who decides, and how a request
moves; which of the contract's roles can be requested, its terms of use, and how
long an approval lasts.

Pure: the router gathers the facts about the caller and the port, every rule
lives here. The contract is the ODCS document at the port's pinned version.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from backend.domain.value_objects.user_role import UserRole

if TYPE_CHECKING:
    import uuid

VALIDITY_DAYS = (30, 90, 180)
DEFAULT_VALIDITY_DAYS = 90
# From this long before expiry the grantee and the producer see Renew.
RENEWAL_WINDOW = timedelta(days=14)

LIVE_STATUSES = ("pending", "approved")
TERMINAL_STATUSES = frozenset({"rejected", "cancelled", "revoked", "expired"})

Action = Literal["approve", "reject", "cancel", "revoke", "expire"]

_TRANSITIONS: dict[tuple[str, str], str] = {
    ("pending", "approve"): "approved",
    ("pending", "reject"): "rejected",
    ("pending", "cancel"): "cancelled",
    ("approved", "revoke"): "revoked",
    ("approved", "expire"): "expired",
}

OWN_DOMAIN = "Your domain already reads this port"
LIVE_EXISTS = "A request for this port is already pending or approved"
RETIRED = "This product is retired"
NOT_APPROVED = "This port's contract is not approved yet"
NO_READ_ROLE = "This contract offers no read access"
ACCEPT_TERMS = "Accept the contract's terms of use"
DEPRECATED = "This product is deprecated"

# The role a contract that declares none offers.
IMPLICIT_ROLE = "read"


@dataclass(frozen=True)
class Actor:
    """The caller: their platform role and the domains they are a member of."""

    user_id: uuid.UUID
    role: UserRole
    member_of: frozenset[uuid.UUID]


@dataclass(frozen=True)
class RoleOption:
    """A role of the contract as the request modal offers it."""

    name: str
    access: str
    requestable: bool
    first_level_approvers: str


@dataclass(frozen=True)
class Terms:
    usage: str
    limitations: str


@dataclass(frozen=True)
class PortContext:
    """What the rules need to know about the requested port."""

    producing_domain_id: uuid.UUID
    product_status: str
    roles: list[RoleOption]
    terms: Terms | None
    contract_version: str
    contract_published: bool


class AccessRefused(Exception):
    """A request, decision or transition the rules refuse; `status` is the HTTP
    status the API answers with, `message` the text the person reads."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _is_admin(actor: Actor) -> bool:
    return actor.role == UserRole.PLATFORM_ADMIN


def _speaks_for(actor: Actor, domain_id: uuid.UUID) -> bool:
    """A Data Owner or Data Steward member of the domain, or a Platform Admin."""
    return _is_admin(actor) or (
        domain_id in actor.member_of
        and actor.role in (UserRole.DATA_OWNER, UserRole.DATA_STEWARD)
    )


def role_options(contract: dict[str, Any]) -> list[RoleOption]:
    """The contract-level ODCS roles; only those whose access is read (or not
    stated) can be requested. Without roles, the implicit `read`."""
    declared = [
        r
        for r in contract.get("roles") or []
        if isinstance(r, dict) and str(r.get("role") or "").strip()
    ]
    if not declared:
        return [RoleOption(IMPLICIT_ROLE, "read", True, "")]
    options = []
    for r in declared:
        access = str(r.get("access") or "read").strip()
        options.append(
            RoleOption(
                name=str(r["role"]).strip(),
                access=access,
                requestable=access.lower() == "read",
                first_level_approvers=str(r.get("firstLevelApprovers") or ""),
            )
        )
    return options


def terms(contract: dict[str, Any]) -> Terms | None:
    """The contract's ODCS usage and limitations; None when it states neither."""
    description = contract.get("description")
    if not isinstance(description, dict):
        return None
    usage = str(description.get("usage") or "").strip()
    limitations = str(description.get("limitations") or "").strip()
    if not (usage or limitations):
        return None
    return Terms(usage, limitations)


def _check_role(port: PortContext, role: str) -> None:
    if not any(o.requestable for o in port.roles):
        raise AccessRefused(422, NO_READ_ROLE)
    option = next((o for o in port.roles if o.name == role), None)
    if option is None:
        raise AccessRefused(422, f"The contract has no role {role}")
    if not option.requestable:
        raise AccessRefused(422, "Only read access can be requested")


def check_request(
    actor: Actor,
    grantee_domain_id: uuid.UUID | None,
    port: PortContext,
    role: str,
    accepted_terms_version: str | None,
    has_live: bool,
) -> list[str]:
    """Refuses a request the rules do not allow; the warnings of one they do.

    The grantee is the actor when `grantee_domain_id` is None. `has_live` says
    whether a request that would conflict with this one is pending or approved.
    """
    if grantee_domain_id is not None and not _speaks_for(actor, grantee_domain_id):
        raise AccessRefused(
            403, "Only a Data Owner or Data Steward of that domain can request for it"
        )
    if port.product_status == "retired":
        raise AccessRefused(409, RETIRED)
    own = (
        grantee_domain_id == port.producing_domain_id
        if grantee_domain_id is not None
        else port.producing_domain_id in actor.member_of
    )
    if own:
        raise AccessRefused(409, OWN_DOMAIN)
    if not port.contract_published:
        raise AccessRefused(409, NOT_APPROVED)
    if has_live:
        raise AccessRefused(409, LIVE_EXISTS)
    _check_role(port, role)
    if port.terms is not None and accepted_terms_version != port.contract_version:
        raise AccessRefused(422, ACCEPT_TERMS)
    return [DEPRECATED] if port.product_status == "deprecated" else []


def can_decide(
    actor: Actor, producing_domain_id: uuid.UUID, requested_by: uuid.UUID | None
) -> bool:
    """Approve, reject or revoke: a Data Owner member of the producing domain, or
    a Platform Admin; never the requester on their own request, unless admin."""
    if _is_admin(actor):
        return True
    if requested_by == actor.user_id:
        return False
    return actor.role == UserRole.DATA_OWNER and producing_domain_id in actor.member_of


def can_cancel(actor: Actor, requested_by: uuid.UUID | None) -> bool:
    return _is_admin(actor) or requested_by == actor.user_id


def can_relinquish(
    actor: Actor,
    grantee_user_id: uuid.UUID | None,
    grantee_domain_id: uuid.UUID | None,
) -> bool:
    """The grantee gives up approved access: the person, or a Data Owner or
    Data Steward of the grantee domain."""
    if grantee_user_id is not None:
        return grantee_user_id == actor.user_id
    return grantee_domain_id is not None and _speaks_for(actor, grantee_domain_id)


def next_status(status: str, action: Action) -> str:
    target = _TRANSITIONS.get((status, action))
    if target is None:
        raise AccessRefused(409, f"Cannot {action} a {status} request")
    return target


def expiry(now: datetime, valid_days: int | None, is_admin: bool) -> datetime | None:
    if valid_days is None:
        if not is_admin:
            raise AccessRefused(422, "Only a Platform Admin can approve without expiry")
        return None
    if valid_days not in VALIDITY_DAYS:
        raise AccessRefused(422, "Valid for 30, 90 or 180 days")
    return now + timedelta(days=valid_days)


def in_renewal_window(expires_at: datetime | None, now: datetime) -> bool:
    if expires_at is None:
        return False
    return now <= expires_at <= now + RENEWAL_WINDOW
