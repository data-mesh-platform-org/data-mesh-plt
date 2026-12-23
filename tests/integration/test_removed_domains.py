"""The record of each deleted domain, on a throwaway Postgres (TEST_DATABASE_URL).
Each test runs in a rolled-back transaction."""

import json
import uuid

import asyncpg
import pytest

from backend.domain.entities.domain import RemovedDomain
from backend.infra.repositories.domain_repository import PostgresDomainRepository
from tests.integration.odps_schema import (
    DATABASE_URL,
    REMOVED_DOMAINS_SQL,
    requires_database,
    run_removed_domains,
    with_people,
)

pytestmark = requires_database


@pytest.fixture
async def conn():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await with_people(conn)
        await run_removed_domains(conn)
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


@pytest.fixture
def repo(conn):
    return PostgresDomainRepository(conn)


@pytest.fixture
async def admin(conn) -> uuid.UUID:
    return await conn.fetchval(
        "INSERT INTO iam.users (name, email) VALUES ('Ana', 'ana@example.com')"
        " RETURNING id"
    )


async def _record(conn, domain_id):
    return await conn.fetchrow(
        "SELECT * FROM catalog.removed_domains WHERE id = $1", domain_id
    )


async def test_deleting_a_domain_records_it(conn, repo, admin):
    domain = await repo.create("Meu Coração", "", None)
    assert await repo.delete(domain.id, admin) is True
    assert await repo.get_by_id(domain.id) is None
    assert await repo.list_removed() == [RemovedDomain(domain.id, "Meu Coração")]
    row = await _record(conn, domain.id)
    assert (row["removed_by"], row["cleared_at"]) == (admin, None)
    assert row["removed_at"] is not None


async def test_deleting_an_unknown_domain_records_nothing(repo, admin):
    assert await repo.delete(uuid.uuid4(), admin) is False
    assert await repo.list_removed() == []


async def test_a_domain_still_in_use_is_neither_deleted_nor_recorded(conn, repo, admin):
    domain = await repo.create("Risco", "", None)
    await conn.execute(
        "INSERT INTO catalog.data_products (name, domain_id) VALUES ('P', $1)",
        domain.id,
    )
    # A savepoint, as each statement has outside this test's transaction.
    with pytest.raises(ValueError, match="still use it"):
        async with conn.transaction():
            await repo.delete(domain.id, admin)
    assert await repo.get_by_id(domain.id) is not None
    assert await repo.list_removed() == []


async def test_a_held_domain_stays_listed_with_what_it_holds(conn, repo, admin):
    domain = await repo.create("Risco", "", None)
    await repo.delete(domain.id, admin)
    assert await repo.record_removal(domain.id, False, ["schema dev.risco_x"]) is True
    assert await repo.list_removed() == [RemovedDomain(domain.id, "Risco")]
    row = await _record(conn, domain.id)
    assert json.loads(row["holds"]) == ["schema dev.risco_x"]


async def test_a_cleared_domain_is_no_longer_listed(conn, repo, admin):
    domain = await repo.create("Risco", "", None)
    await repo.delete(domain.id, admin)
    await repo.record_removal(domain.id, False, ["schema dev.risco_x"])
    assert await repo.record_removal(domain.id, True, []) is True
    assert await repo.list_removed() == []
    first = await _record(conn, domain.id)
    assert first["cleared_at"] is not None
    assert json.loads(first["holds"]) == []
    # A report sent twice changes nothing.
    assert await repo.record_removal(domain.id, True, []) is True
    assert (await _record(conn, domain.id))["cleared_at"] == first["cleared_at"]


async def test_recording_an_unknown_removal_is_false(repo):
    live = await repo.create("Risco", "", None)
    assert await repo.record_removal(live.id, True, []) is False
    assert await repo.record_removal(uuid.uuid4(), True, []) is False


async def test_the_oldest_removal_comes_first(conn, repo, admin):
    first = await repo.create("Zeta", "", None)
    second = await repo.create("Alfa", "", None)
    for domain in (first, second):
        await repo.delete(domain.id, admin)
    # now() is the transaction's time, the same for both here.
    await conn.execute(
        "UPDATE catalog.removed_domains SET removed_at = removed_at - interval '1 day'"
        " WHERE id = $1",
        first.id,
    )
    assert [d.name for d in await repo.list_removed()] == ["Zeta", "Alfa"]


async def test_the_record_outlives_the_person(conn, repo, admin):
    domain = await repo.create("Risco", "", None)
    await repo.delete(domain.id, admin)
    await conn.execute("DELETE FROM iam.users WHERE id = $1", admin)
    assert (await _record(conn, domain.id))["removed_by"] is None


async def test_the_rollback_drops_the_table(conn):
    text = REMOVED_DOMAINS_SQL.read_text(encoding="utf-8")
    tail = text.split("-- ROLLBACK", 1)[1].splitlines()[1:]
    await conn.execute(
        "\n".join(line.removeprefix("-- ") for line in tail if line.strip())
    )
    assert await conn.fetchval("SELECT to_regclass('catalog.removed_domains')") is None
