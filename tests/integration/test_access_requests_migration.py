"""The access requests migration, on a throwaway Postgres (TEST_DATABASE_URL)."""

import uuid

import asyncpg
import pytest

from tests.integration.odps_schema import (
    ACCESS_REQUESTS_SQL,
    DATABASE_URL,
    requires_database,
    run_access_requests,
    with_people,
)

pytestmark = requires_database

_TABLES = """
    SELECT table_name FROM information_schema.tables
    WHERE table_schema = 'catalog'
      AND table_name IN ('access_requests', 'access_grant_state',
                         'access_reconcile_runs')
    ORDER BY table_name
"""


@pytest.fixture
async def conn():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await with_people(conn)
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


def _rollback_sql() -> str:
    """The commented ROLLBACK statements at the end of the migration."""
    text = ACCESS_REQUESTS_SQL.read_text(encoding="utf-8")
    tail = text.split("-- ROLLBACK", 1)[1].splitlines()[1:]
    return "\n".join(line.removeprefix("-- ") for line in tail if line.strip())


async def _port(conn) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A product of domain Risco, a user and the domain Cobranca."""
    risco = await conn.fetchval(
        "INSERT INTO catalog.domains (name) VALUES ('Risco') RETURNING id"
    )
    product = await conn.fetchval(
        "INSERT INTO catalog.data_products (name, domain_id) VALUES ('P', $1)"
        " RETURNING id",
        risco,
    )
    user = await conn.fetchval(
        "INSERT INTO iam.users (name, email) VALUES ('ana', 'ana@x.io') RETURNING id"
    )
    cobranca = await conn.fetchval(
        "INSERT INTO catalog.domains (name) VALUES ('Cobranca') RETURNING id"
    )
    return product, user, cobranca


async def _request(conn, product, status, *, user=None, domain=None):
    await conn.execute(
        "INSERT INTO catalog.access_requests (product_id, port_name, contract_id,"
        " grantee_user_id, grantee_domain_id, status)"
        " VALUES ($1, 'exposicao', $2, $3, $4, $5)",
        product,
        uuid.uuid4(),
        user,
        domain,
        status,
    )


async def test_the_three_tables_exist(conn):
    await run_access_requests(conn)
    rows = await conn.fetch(_TABLES)
    assert [r["table_name"] for r in rows] == [
        "access_grant_state",
        "access_reconcile_runs",
        "access_requests",
    ]


async def test_a_request_names_exactly_one_grantee(conn):
    await run_access_requests(conn)
    product, user, domain = await _port(conn)
    # Each refused insert in its own savepoint, so the next one can run.
    with pytest.raises(asyncpg.CheckViolationError):
        async with conn.transaction():
            await _request(conn, product, "pending", user=user, domain=domain)
    with pytest.raises(asyncpg.CheckViolationError):
        async with conn.transaction():
            await _request(conn, product, "pending")


async def test_a_second_pending_request_for_the_same_grantee_is_refused(conn):
    await run_access_requests(conn)
    product, user, _ = await _port(conn)
    await _request(conn, product, "pending", user=user)
    with pytest.raises(asyncpg.UniqueViolationError):
        await _request(conn, product, "pending", user=user)


async def test_a_renewal_is_pending_while_the_access_it_renews_is_approved(conn):
    await run_access_requests(conn)
    product, user, domain = await _port(conn)
    await _request(conn, product, "approved", user=user)
    await _request(conn, product, "pending", user=user)
    await _request(conn, product, "approved", domain=domain)
    await _request(conn, product, "pending", domain=domain)
    # Decided requests do not count: a new request may follow a rejected one.
    await _request(conn, product, "rejected", user=user)
    count = await conn.fetchval("SELECT count(*) FROM catalog.access_requests")
    assert count == 5


async def test_an_unknown_status_is_refused(conn):
    await run_access_requests(conn)
    product, user, _ = await _port(conn)
    with pytest.raises(asyncpg.CheckViolationError):
        await _request(conn, product, "granted", user=user)


async def test_a_grant_state_needs_a_known_result(conn):
    await run_access_requests(conn)
    product, _, _ = await _port(conn)
    insert = (
        "INSERT INTO catalog.access_grant_state"
        " (product_id, port_name, environment, securable, principal, result)"
        " VALUES ($1, 'exposicao', 'dev', 'dev.risco_p.t', 'ana@x.io', $2)"
    )
    await conn.execute(insert, product, "applied")
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(insert.replace("'dev'", "'pro'"), product, "granted")


async def test_the_rollback_drops_everything(conn):
    await run_access_requests(conn)
    await conn.execute(_rollback_sql())
    assert await conn.fetch(_TABLES) == []
