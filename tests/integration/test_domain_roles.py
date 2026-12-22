"""One role per domain membership: the migration that converts them, and what keeps
a domain's roles right, on a throwaway Postgres (TEST_DATABASE_URL). Unless it says
otherwise, each test runs in a rolled-back transaction."""

import asyncpg
import pytest

from tests.integration.odps_schema import (
    DATABASE_URL,
    DOMAIN_ROLES_SQL,
    before_domain_roles,
    requires_database,
    run_domain_roles,
)

pytestmark = requires_database


@pytest.fixture
async def conn():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


async def _person(conn, name, role="DATA_CONSUMER"):
    return await conn.fetchval(
        "INSERT INTO iam.users (name, email, role) VALUES ($1, $2, $3) RETURNING id",
        name,
        f"{name}@example.com",
        role,
    )


# --- the migration ----------------------------------------------------------------

# (platform role, registered owner, member role before or None) -> role after or None
CASES = [
    ("DATA_CONSUMER", True, None, "owner"),
    ("DATA_STEWARD", True, "member", "owner"),
    ("PLATFORM_ADMIN", True, None, "owner"),
    ("DATA_OWNER", False, "member", "owner"),
    ("DATA_STEWARD", False, "maintainer", "steward"),
    ("DATA_CONSUMER", False, "maintainer", "member"),
    ("PLATFORM_ADMIN", False, "member", "member"),
    ("DATA_OWNER", False, None, None),
]


async def _before(conn):
    """One domain and one person per case. Returns each domain with its person."""
    await before_domain_roles(conn)
    made = []
    for i, (platform_role, registered, member_role, _) in enumerate(CASES):
        person = await _person(conn, f"p{i}", platform_role)
        domain = await conn.fetchval(
            "INSERT INTO catalog.domains (name, owner_id) VALUES ($1, $2) RETURNING id",
            f"d{i}",
            person if registered else None,
        )
        if member_role:
            await conn.execute(
                "INSERT INTO catalog.domain_members (domain_id, user_id, role)"
                " VALUES ($1, $2, $3)",
                domain,
                person,
                member_role,
            )
        made.append((domain, person))
    return made


async def _roles(conn):
    rows = await conn.fetch("SELECT domain_id, user_id, role FROM catalog.domain_members")
    return {(r["domain_id"], r["user_id"]): r["role"] for r in rows}


async def _untouched(conn):
    return (
        await conn.fetch("SELECT id, role FROM iam.users ORDER BY name"),
        await conn.fetch("SELECT id, owner_id FROM catalog.domains ORDER BY name"),
    )


# `admin` runs the migrations where it owns the tables.
@pytest.mark.parametrize("runs_as", ["postgres", "admin"])
async def test_each_membership_gets_its_role_in_the_domain(conn, runs_as):
    made = await _before(conn)
    before = await _untouched(conn)
    if runs_as == "admin":
        await conn.execute("""
            ALTER SCHEMA catalog OWNER TO admin;
            ALTER SCHEMA iam OWNER TO admin;
            ALTER TABLE iam.users OWNER TO admin;
            ALTER TABLE catalog.domains OWNER TO admin;
            ALTER TABLE catalog.domain_members OWNER TO admin;
            SET LOCAL ROLE admin;
        """)
    await run_domain_roles(conn)
    assert await _roles(conn) == {
        key: after for key, (*_, after) in zip(made, CASES, strict=True) if after
    }
    assert await _untouched(conn) == before


async def test_the_old_role_is_refused(conn):
    [(domain, _), *_] = await _before(conn)
    await run_domain_roles(conn)
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute(
            "INSERT INTO catalog.domain_members (domain_id, user_id, role)"
            " VALUES ($1, $2, 'maintainer')",
            domain,
            await _person(conn, "new"),
        )


def _rollback_sql() -> str:
    """The rollback as the migration's own comment states it."""
    text = DOMAIN_ROLES_SQL.read_text(encoding="utf-8")
    comment = text.split("-- ROLLBACK (run manually if needed):\n", 1)[1]
    lines = comment.split("-- ====", 1)[0].splitlines()
    return "\n".join(line.removeprefix("-- ") for line in lines)


async def test_the_rollback_finds_the_old_roles_only(conn):
    made = await _before(conn)
    await run_domain_roles(conn)
    await conn.execute(_rollback_sql())
    assert await _roles(conn) == {
        key: "member" if after == "member" else "maintainer"
        for key, (*_, after) in zip(made, CASES, strict=True)
        if after
    }
    with pytest.raises(asyncpg.CheckViolationError):
        await conn.execute("UPDATE catalog.domain_members SET role = 'owner'")
