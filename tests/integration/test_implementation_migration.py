"""The implementation column migration, on a throwaway Postgres (TEST_DATABASE_URL)."""

import asyncpg
import pytest

from tests.integration.odps_schema import (
    DATABASE_URL,
    before_plan_1,
    requires_database,
    run_implementation,
    run_plan_1,
    run_plan_2,
)

pytestmark = requires_database


@pytest.fixture
async def conn():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await before_plan_1(conn)
        await run_plan_1(conn)
        await run_plan_2(conn)
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


async def test_existing_products_read_no_implementation(conn):
    domain = await conn.fetchval(
        "INSERT INTO catalog.domains (name) VALUES ('Risco') RETURNING id"
    )
    product = await conn.fetchval(
        "INSERT INTO catalog.data_products (name, domain_id) VALUES ('P', $1)"
        " RETURNING id",
        domain,
    )
    await run_implementation(conn)
    assert (
        await conn.fetchval(
            "SELECT implementation FROM catalog.data_products WHERE id = $1", product
        )
        is None
    )


async def test_the_column_is_nullable_jsonb(conn):
    await run_implementation(conn)
    row = await conn.fetchrow(
        "SELECT data_type, is_nullable FROM information_schema.columns"
        " WHERE table_schema = 'catalog' AND table_name = 'data_products'"
        " AND column_name = 'implementation'"
    )
    assert (row["data_type"], row["is_nullable"]) == ("jsonb", "YES")
