"""Who may request, decide and move an access request; roles, terms and validity."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from backend.domain.data_access import (
    DEFAULT_VALIDITY_DAYS,
    RENEWAL_WINDOW,
    VALIDITY_DAYS,
    AccessRefused,
    Actor,
    PortContext,
    RoleOption,
    Terms,
    can_cancel,
    can_decide,
    can_relinquish,
    check_request,
    expiry,
    in_renewal_window,
    next_status,
    role_options,
    terms,
)
from backend.domain.value_objects.domain_role import DomainRole

PRODUCER = uuid.uuid4()
CONSUMER = uuid.uuid4()
NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
READ = RoleOption("read", "read", True, "")
WRITE = RoleOption("writer", "write", False, "")
OWNER, STEWARD, MEMBER = DomainRole.OWNER, DomainRole.STEWARD, DomainRole.MEMBER


def _actor(roles=None, admin=False):
    """`roles`: the caller's role in each of their domains."""
    return Actor(uuid.uuid4(), admin, roles or {})


def _port(
    status="active", roles=(READ,), with_terms=False, version="1.2.0", published=True
):
    return PortContext(
        producing_domain_id=PRODUCER,
        product_status=status,
        roles=list(roles),
        terms=Terms("credit risk only", "") if with_terms else None,
        contract_version=version,
        contract_published=published,
    )


def _refusal(**kwargs) -> tuple[int, str]:
    args = {
        "actor": _actor(),
        "grantee_domain_id": None,
        "port": _port(),
        "role": "read",
        "accepted_terms_version": None,
        "has_live": False,
    } | kwargs
    with pytest.raises(AccessRefused) as refused:
        check_request(**args)
    return refused.value.status, refused.value.message


def _warnings(**kwargs) -> list[str]:
    args = {
        "actor": _actor(),
        "grantee_domain_id": None,
        "port": _port(),
        "role": "read",
        "accepted_terms_version": None,
        "has_live": False,
    } | kwargs
    return check_request(**args)


# --- transitions -------------------------------------------------------------

_ALLOWED = {
    ("pending", "approve"): "approved",
    ("pending", "reject"): "rejected",
    ("pending", "cancel"): "cancelled",
    ("approved", "revoke"): "revoked",
    ("approved", "expire"): "expired",
}
_STATUSES = ("pending", "approved", "rejected", "cancelled", "revoked", "expired")
_ACTIONS = ("approve", "reject", "cancel", "revoke", "expire")


@pytest.mark.parametrize("status", _STATUSES)
@pytest.mark.parametrize("action", _ACTIONS)
def test_every_status_and_action(status, action):
    expected = _ALLOWED.get((status, action))
    if expected:
        assert next_status(status, action) == expected
        return
    with pytest.raises(AccessRefused) as refused:
        next_status(status, action)
    assert (refused.value.status, refused.value.message) == (
        409,
        f"Cannot {action} a {status} request",
    )


# --- requesting ----------------------------------------------------------------


def test_anyone_requests_for_themselves():
    assert _warnings() == []


def test_a_port_whose_contract_no_one_approved_cannot_be_requested():
    assert _refusal(port=_port(published=False)) == (
        409,
        "This port's contract is not approved yet",
    )


def test_a_member_of_the_producing_domain_already_reads_the_port():
    actor = _actor({PRODUCER: MEMBER})
    assert _refusal(actor=actor) == (409, "Your domain already reads this port")


def test_the_producing_domain_already_reads_its_own_port():
    actor = _actor(admin=True)
    assert _refusal(actor=actor, grantee_domain_id=PRODUCER) == (
        409,
        "Your domain already reads this port",
    )


def test_a_live_request_refuses_another():
    assert _refusal(has_live=True) == (
        409,
        "A request for this port is already pending or approved",
    )


def test_a_retired_product_refuses_requests():
    assert _refusal(port=_port(status="retired")) == (409, "This product is retired")


def test_a_deprecated_product_accepts_with_a_warning():
    assert _warnings(port=_port(status="deprecated")) == ["This product is deprecated"]


@pytest.mark.parametrize(
    ("roles", "admin", "allowed"),
    [
        ({CONSUMER: OWNER}, False, True),
        ({CONSUMER: STEWARD}, False, True),
        ({CONSUMER: MEMBER}, False, False),
        ({}, False, False),
        ({PRODUCER: OWNER, CONSUMER: MEMBER}, False, False),
        ({}, True, True),
    ],
)
def test_who_requests_for_a_domain(roles, admin, allowed):
    actor = _actor(roles, admin)
    if allowed:
        assert _warnings(actor=actor, grantee_domain_id=CONSUMER) == []
    else:
        assert _refusal(actor=actor, grantee_domain_id=CONSUMER) == (
            403,
            "Only an Owner or Steward of that domain can request for it",
        )


def test_a_steward_of_the_producer_and_the_consumer_requests_for_the_consumer():
    """Requesting for another domain is not reading through one's own."""
    actor = _actor({PRODUCER: STEWARD, CONSUMER: STEWARD})
    assert _warnings(actor=actor, grantee_domain_id=CONSUMER) == []


def test_an_unknown_role_is_refused():
    assert _refusal(role="admin") == (422, "The contract has no role admin")


def test_a_role_that_does_not_read_is_refused():
    port = _port(roles=(READ, WRITE))
    assert _refusal(port=port, role="writer") == (
        422,
        "Only read access can be requested",
    )


def test_a_contract_without_a_read_role_offers_no_read_access():
    port = _port(roles=(WRITE,))
    assert _refusal(port=port, role="writer") == (
        422,
        "This contract offers no read access",
    )
    assert _refusal(port=port, role="read") == (
        422,
        "This contract offers no read access",
    )


def test_terms_must_be_accepted_at_the_ports_version():
    port = _port(with_terms=True)
    assert _refusal(port=port) == (422, "Accept the contract's terms of use")
    assert _refusal(port=port, accepted_terms_version="1.1.0") == (
        422,
        "Accept the contract's terms of use",
    )
    assert _warnings(port=port, accepted_terms_version="1.2.0") == []


def test_a_contract_without_terms_needs_no_acceptance():
    assert _warnings(port=_port(with_terms=False), accepted_terms_version=None) == []


def test_permission_is_checked_before_anything_else():
    status, _ = _refusal(
        actor=_actor(),
        grantee_domain_id=CONSUMER,
        port=_port(status="retired"),
        has_live=True,
    )
    assert status == 403


# --- deciding ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("roles", "admin", "is_requester", "allowed"),
    [
        ({}, True, False, True),
        ({PRODUCER: OWNER}, False, False, True),
        ({CONSUMER: OWNER}, False, False, False),
        ({CONSUMER: OWNER, PRODUCER: STEWARD}, False, False, False),
        ({PRODUCER: MEMBER}, False, False, False),
        ({PRODUCER: OWNER}, False, True, False),
        ({}, True, True, True),
    ],
)
def test_who_decides(roles, admin, is_requester, allowed):
    actor = _actor(roles, admin)
    requested_by = actor.user_id if is_requester else uuid.uuid4()
    assert can_decide(actor, PRODUCER, requested_by) is allowed


def test_a_request_with_no_requester_left_is_decided_by_the_owner():
    actor = _actor({PRODUCER: OWNER})
    assert can_decide(actor, PRODUCER, None) is True


def test_the_requester_cancels():
    actor = _actor()
    assert can_cancel(actor, actor.user_id) is True
    assert can_cancel(actor, uuid.uuid4()) is False
    assert can_cancel(_actor(admin=True), uuid.uuid4()) is True


@pytest.mark.parametrize(
    ("roles", "grantee", "allowed"),
    [
        ({}, "self", True),
        ({}, "other", False),
        ({CONSUMER: OWNER}, "domain", True),
        ({CONSUMER: STEWARD}, "domain", True),
        ({CONSUMER: MEMBER}, "domain", False),
        ({PRODUCER: OWNER}, "domain", False),
    ],
)
def test_the_grantee_relinquishes(roles, grantee, allowed):
    actor = _actor(roles)
    user = {"self": actor.user_id, "other": uuid.uuid4(), "domain": None}[grantee]
    domain = CONSUMER if grantee == "domain" else None
    assert can_relinquish(actor, user, domain) is allowed


# --- roles and terms -------------------------------------------------------------


def test_a_contract_without_roles_offers_the_implicit_read():
    assert role_options({}) == [RoleOption("read", "read", True, "")]
    assert role_options({"roles": []}) == [RoleOption("read", "read", True, "")]


def test_read_is_case_insensitive():
    contract = {"roles": [{"role": "analyst", "access": "Read"}]}
    assert role_options(contract) == [RoleOption("analyst", "Read", True, "")]


def test_a_role_without_access_reads():
    contract = {"roles": [{"role": "analyst", "firstLevelApprovers": "CRO"}]}
    assert role_options(contract) == [RoleOption("analyst", "read", True, "CRO")]


def test_a_write_role_is_shown_but_not_requestable():
    contract = {"roles": [{"role": "loader", "access": "write"}]}
    assert role_options(contract) == [RoleOption("loader", "write", False, "")]


def test_a_mix_of_roles():
    contract = {
        "roles": [
            {"role": "analyst", "access": "read", "firstLevelApprovers": "CRO"},
            {"role": "loader", "access": "write"},
            {"access": "read"},
        ]
    }
    assert role_options(contract) == [
        RoleOption("analyst", "read", True, "CRO"),
        RoleOption("loader", "write", False, ""),
    ]


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ({"usage": "u", "limitations": "l"}, Terms("u", "l")),
        ({"usage": "u"}, Terms("u", "")),
        ({"limitations": "l", "purpose": "p"}, Terms("", "l")),
        ({"purpose": "p"}, None),
        ({"usage": "  ", "limitations": ""}, None),
        (None, None),
    ],
)
def test_terms(description, expected):
    contract = {} if description is None else {"description": description}
    assert terms(contract) == expected


def test_terms_of_a_contract_whose_description_is_text():
    assert terms({"description": "free text"}) is None


# --- validity ------------------------------------------------------------------


def test_validity_choices():
    assert VALIDITY_DAYS == (30, 90, 180)
    assert DEFAULT_VALIDITY_DAYS == 90
    assert RENEWAL_WINDOW == timedelta(days=14)


@pytest.mark.parametrize("days", [30, 90, 180])
def test_expiry_in_days(days):
    assert expiry(NOW, days, is_admin=False) == NOW + timedelta(days=days)


def test_any_other_validity_is_refused():
    with pytest.raises(AccessRefused) as refused:
        expiry(NOW, 45, is_admin=True)
    assert (refused.value.status, refused.value.message) == (
        422,
        "Valid for 30, 90 or 180 days",
    )


def test_no_expiry_is_for_admins():
    assert expiry(NOW, None, is_admin=True) is None
    with pytest.raises(AccessRefused) as refused:
        expiry(NOW, None, is_admin=False)
    assert (refused.value.status, refused.value.message) == (
        422,
        "Only a Platform Admin can approve without expiry",
    )


@pytest.mark.parametrize(
    ("days_left", "inside"),
    [(15, False), (14, True), (0, True), (-1, False)],
)
def test_renewal_window(days_left, inside):
    assert in_renewal_window(NOW + timedelta(days=days_left), NOW) is inside


def test_access_without_expiry_is_never_renewed():
    assert in_renewal_window(None, NOW) is False
