"""Each member of a domain is read once, on a throwaway Postgres
(TEST_DATABASE_URL). Each test runs in a rolled-back transaction."""

import uuid

import asyncpg
import pytest

from backend.domain.interfaces.domain_repository import AlreadyMember, UnknownUser
from backend.domain.value_objects.domain_role import DomainRole
from backend.infra.repositories.domain_repository import PostgresDomainRepository
from tests.integration.odps_schema import DATABASE_URL, requires_database, with_domains

pytestmark = requires_database


@pytest.fixture
async def repo():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await with_domains(conn)
        yield PostgresDomainRepository(conn)
    finally:
        await tx.rollback()
        await conn.close()


async def _person(repo, name, email):
    return await repo.db.fetchval(
        "INSERT INTO iam.users (name, email) VALUES ($1, $2) RETURNING id;", name, email
    )


async def _contracts(repo, domain_id, n):
    for i in range(n):
        await repo.db.execute(
            "INSERT INTO catalog.data_contracts (title, domain_id) VALUES ($1, $2);",
            f"c{i}",
            domain_id,
        )


# One contract hides the problem: it takes two to repeat a member.
@pytest.mark.parametrize("contracts", [0, 1, 3])
async def test_each_member_is_read_once_whatever_the_contracts(repo, contracts):
    domain = await repo.create("Risco", "", None)
    # Created and added out of order: the list goes by name.
    bia = await _person(repo, "bia", "bia@example.com")
    ana = await _person(repo, "ana", "ana@example.com")
    await repo.add_member(domain.id, bia, DomainRole.MEMBER)
    await repo.add_member(domain.id, ana, DomainRole.STEWARD)
    await _contracts(repo, domain.id, contracts)
    for read in (await repo.get_by_id(domain.id), (await repo.list())[0]):
        assert [(m.user_id, m.role) for m in read.members] == [
            (ana, DomainRole.STEWARD),
            (bia, DomainRole.MEMBER),
        ]
        assert all(isinstance(m.role, DomainRole) for m in read.members)
        assert read.contract_count == contracts


async def test_two_people_with_the_same_name_are_both_members(repo):
    domain = await repo.create("Risco", "", None)
    people = {await _person(repo, "ana", f"ana{i}@example.com") for i in (1, 2)}
    for person in people:
        await repo.add_member(domain.id, person, DomainRole.MEMBER)
    await _contracts(repo, domain.id, 2)
    members = (await repo.get_by_id(domain.id)).members
    assert len(members) == 2
    assert {m.user_id for m in members} == people


async def test_a_domain_without_members_reads_an_empty_list(repo):
    domain = await repo.create("Risco", "", None)
    await _contracts(repo, domain.id, 2)
    assert (await repo.get_by_id(domain.id)).members == []


async def test_adding_a_member_again_is_refused_and_keeps_the_role(repo):
    domain = await repo.create("Risco", "", None)
    ana = await _person(repo, "ana", "ana@example.com")
    await repo.add_member(domain.id, ana, DomainRole.STEWARD)
    with pytest.raises(AlreadyMember):
        await repo.add_member(domain.id, ana, DomainRole.MEMBER)
    assert [m.role for m in (await repo.get_by_id(domain.id)).members] == [DomainRole.STEWARD]


async def test_adding_an_unknown_user_is_refused(repo):
    domain = await repo.create("Risco", "", None)
    with pytest.raises(UnknownUser):
        await repo.add_member(domain.id, uuid.uuid4(), DomainRole.MEMBER)
