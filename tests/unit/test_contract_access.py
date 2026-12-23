import pytest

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
from backend.domain.value_objects.domain_role import DomainRole

ADMIN = ContractActor(is_admin=True, role=None)
OWNER = ContractActor(is_admin=False, role=DomainRole.OWNER)
STEWARD = ContractActor(is_admin=False, role=DomainRole.STEWARD)
MEMBER = ContractActor(is_admin=False, role=DomainRole.MEMBER)
OUTSIDER = ContractActor(is_admin=False, role=None)
INVITED = ContractActor(is_admin=False, role=None, is_stakeholder=True)

ALL_STATUSES = ("draft", "in_review", "active", "deprecated", "retired")


def test_published_statuses():
    assert {"active", "deprecated", "retired"} == PUBLISHED_STATUSES


@pytest.mark.parametrize("status", ["active", "deprecated", "retired"])
@pytest.mark.parametrize("actor", [MEMBER, OUTSIDER])
def test_everyone_reads_published(status, actor):
    assert can_read(status, actor)


@pytest.mark.parametrize(
    "actor, expected",
    [
        (ADMIN, True),
        (OWNER, True),
        (STEWARD, True),
        (INVITED, True),
        (MEMBER, False),
        (OUTSIDER, False),
    ],
)
@pytest.mark.parametrize("status", ["draft", "in_review"])
def test_drafts_are_read_by_the_domain_and_invited(status, actor, expected):
    assert can_read(status, actor) is expected


def test_published_never_goes_back_to_unpublished():
    for status in PUBLISHED_STATUSES:
        for actor in (ADMIN, OWNER, STEWARD):
            assert not set(allowed_transitions(status, actor)) & {"draft", "in_review"}


@pytest.mark.parametrize(
    "status, actor, expected",
    [
        ("draft", STEWARD, ["in_review"]),
        ("draft", OWNER, ["in_review"]),
        ("draft", ADMIN, ["in_review"]),
        ("in_review", STEWARD, ["draft"]),
        ("in_review", OWNER, ["draft", "active"]),
        ("in_review", ADMIN, ["draft", "active"]),
        ("active", OWNER, ["deprecated", "retired"]),
        ("active", STEWARD, []),
        ("active", ADMIN, ["deprecated", "retired"]),
        ("deprecated", OWNER, ["active", "retired"]),
        ("retired", ADMIN, []),
        ("retired", OWNER, []),
        ("in_review", OUTSIDER, []),
        ("in_review", INVITED, []),
        ("draft", MEMBER, []),
    ],
)
def test_allowed_transitions(status, actor, expected):
    assert allowed_transitions(status, actor) == expected


def test_check_transition_allows_a_listed_move():
    check_transition("in_review", "active", OWNER)
    check_transition("draft", "in_review", STEWARD)


def test_check_transition_forbidden_vs_unknown():
    with pytest.raises(TransitionRefused) as forbidden:
        check_transition("in_review", "active", STEWARD)
    assert forbidden.value.forbidden is True
    assert str(forbidden.value) == (
        "You cannot move this contract from in_review to active."
    )
    with pytest.raises(TransitionRefused) as unknown:
        check_transition("active", "draft", ADMIN)
    assert unknown.value.forbidden is False
    assert str(unknown.value) == "A active contract cannot move to draft."


def test_check_transition_to_the_same_status_is_unknown():
    with pytest.raises(TransitionRefused) as same:
        check_transition("draft", "draft", ADMIN)
    assert same.value.forbidden is False


@pytest.mark.parametrize(
    "status, expected",
    [
        ("draft", True),
        ("in_review", False),
        ("active", True),
        ("deprecated", True),
        ("retired", False),
    ],
)
@pytest.mark.parametrize("actor", [STEWARD, OWNER, ADMIN])
def test_can_edit_by_status(actor, status, expected):
    assert can_edit(status, actor) is expected


@pytest.mark.parametrize("actor", [OUTSIDER, MEMBER, INVITED])
@pytest.mark.parametrize("status", ALL_STATUSES)
def test_no_one_else_edits(actor, status):
    assert can_edit(status, actor) is False


@pytest.mark.parametrize(
    "actor, expected",
    [
        (ADMIN, True),
        (OWNER, True),
        (STEWARD, True),
        (MEMBER, False),
        (OUTSIDER, False),
        (INVITED, False),
    ],
)
def test_can_write(actor, expected):
    assert can_write(actor) is expected


@pytest.mark.parametrize(
    "actor, expected",
    [
        (ADMIN, True),
        (OWNER, True),
        (OUTSIDER, False),
        (STEWARD, False),
        (MEMBER, False),
    ],
)
def test_can_delete(actor, expected):
    assert can_delete(actor) is expected


@pytest.mark.parametrize(
    "actor, draft, published",
    [
        (ADMIN, True, True),
        (OWNER, True, True),
        (STEWARD, True, False),
        (MEMBER, False, False),
        (OUTSIDER, False, False),
        (INVITED, False, False),
    ],
)
def test_a_published_contract_arrives_only_where_the_caller_approves(
    actor, draft, published
):
    for status in ALL_STATUSES:
        expected = published if status in PUBLISHED_STATUSES else draft
        assert can_receive(status, actor) is expected


@pytest.mark.parametrize(
    "status, actor, expected",
    [
        ("draft", STEWARD, True),
        ("in_review", STEWARD, True),
        ("draft", ADMIN, True),
        ("in_review", ADMIN, True),
        ("active", STEWARD, False),
        ("deprecated", ADMIN, False),
        ("retired", ADMIN, False),
        ("draft", OWNER, True),
        ("draft", MEMBER, False),
        ("draft", OUTSIDER, False),
        ("draft", INVITED, False),
    ],
)
def test_can_manage_stakeholders(status, actor, expected):
    assert can_manage_stakeholders(status, actor) is expected
