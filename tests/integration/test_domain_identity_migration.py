"""The domain identity migration, on a throwaway Postgres (TEST_DATABASE_URL)."""

import asyncpg
import pytest

from tests.integration.odps_schema import (
    DATABASE_URL,
    DOMAIN_IDENTITY_SQL,
    before_plan_1,
    requires_database,
    run_domain_identity,
)

pytestmark = requires_database

_COLUMNS = """
    SELECT column_name, data_type, is_nullable FROM information_schema.columns
    WHERE table_schema = 'catalog' AND table_name = 'domains'
      AND column_name IN ('databricks_identity', 'identity_requested_at')
    ORDER BY column_name
"""


@pytest.fixture
async def conn():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await before_plan_1(conn)
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


def _rollback_sql() -> str:
    """The commented ROLLBACK statements at the end of the migration."""
    text = DOMAIN_IDENTITY_SQL.read_text(encoding="utf-8")
    tail = text.split("-- ROLLBACK", 1)[1].splitlines()[1:]
    return "\n".join(line.removeprefix("-- ") for line in tail if line.strip())


async def test_existing_domains_have_no_identity(conn):
    domain = await conn.fetchval(
        "INSERT INTO catalog.domains (name) VALUES ('Risco') RETURNING id"
    )
    await run_domain_identity(conn)
    row = await conn.fetchrow(
        "SELECT databricks_identity, identity_requested_at FROM catalog.domains"
        " WHERE id = $1",
        domain,
    )
    assert (row["databricks_identity"], row["identity_requested_at"]) == (None, None)


async def test_the_columns_are_nullable(conn):
    await run_domain_identity(conn)
    rows = await conn.fetch(_COLUMNS)
    assert [tuple(r) for r in rows] == [
        ("databricks_identity", "jsonb", "YES"),
        ("identity_requested_at", "timestamp with time zone", "YES"),
    ]


async def test_the_rollback_drops_them(conn):
    await run_domain_identity(conn)
    await conn.execute(_rollback_sql())
    assert await conn.fetch(_COLUMNS) == []
