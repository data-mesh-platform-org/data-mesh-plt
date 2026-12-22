"""Published contract versions: the migration that marks them, and the SQL the
contract repository runs on them, on a throwaway Postgres (TEST_DATABASE_URL).
Each test runs in a rolled-back transaction."""

import uuid

import asyncpg
import pytest

from backend.domain.contract_evolution import ContractVersionConflictError
from backend.domain.entities.contract_version import ContractBaseline
from backend.infra.repositories.data_contract_repository import (
    PostgresDataContractRepository,
)
from tests.integration.odps_schema import (
    DATABASE_URL,
    before_plan_1,
    migrated,
    requires_database,
    run_published_versions,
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


async def _domain(conn, name="Risco"):
    return await conn.fetchval(
        "INSERT INTO catalog.domains (name) VALUES ($1) RETURNING id", name
    )


async def _contract(conn, domain_id, status="draft"):
    return await conn.fetchval(
        "INSERT INTO catalog.data_contracts (title, domain_id, status)"
        " VALUES ($1, $2, $3) RETURNING id",
        f"c-{uuid.uuid4()}",
        domain_id,
        status,
    )


# --- the migration ----------------------------------------------------------------


@pytest.mark.parametrize("role", ["postgres", "admin"])
async def test_versions_of_published_contracts_are_published(conn, role):
    """`admin` runs the migrations where it owns the tables, and does not hold
    UPDATE on the history until the migration grants it."""
    await before_plan_1(conn)
    domain = await _domain(conn)
    contracts = {
        status: await _contract(conn, domain, status)
        for status in ("draft", "in_review", "active", "deprecated", "retired")
    }
    for contract_id in contracts.values():
        await conn.execute(
            "INSERT INTO catalog.contract_versions (contract_id, version, yaml_content)"
            " VALUES ($1, '1.0.0', 'a'), ($1, '1.1.0', 'b')",
            contract_id,
        )
    if role == "admin":
        await conn.execute("""
            ALTER SCHEMA catalog OWNER TO admin;
            ALTER TABLE catalog.data_contracts OWNER TO admin;
            ALTER TABLE catalog.contract_versions OWNER TO admin;
            ALTER FUNCTION catalog.reject_contract_version_change() OWNER TO admin;
            SET LOCAL ROLE admin;
        """)
    await run_published_versions(conn)
    rows = await conn.fetch(
        "SELECT dc.status, v.published FROM catalog.contract_versions v"
        " JOIN catalog.data_contracts dc ON dc.id = v.contract_id"
    )
    assert len(rows) == 10
    assert {r["status"] for r in rows if r["published"]} == {
        "active",
        "deprecated",
        "retired",
    }
    assert {r["status"] for r in rows if not r["published"]} == {"draft", "in_review"}


async def _versions(conn):
    """A contract with version 1.0.0 published and 2.0.0 not."""
    await migrated(conn)
    contract_id = await _contract(conn, await _domain(conn))
    await conn.execute(
        "INSERT INTO catalog.contract_versions"
        " (contract_id, version, yaml_content, published)"
        " VALUES ($1, '1.0.0', 'a', true), ($1, '2.0.0', 'b', false)",
        contract_id,
    )
    return contract_id


@pytest.mark.parametrize("change", ["yaml_content = 'x'", "published = false"])
async def test_a_published_version_never_changes(conn, change):
    await _versions(conn)
    with pytest.raises(asyncpg.RaiseError, match=r"immutable \(UPDATE\)"):
        await conn.execute(
            f"UPDATE catalog.contract_versions SET {change} WHERE published"
        )


async def test_a_version_not_published_yet_can_change(conn):
    contract_id = await _versions(conn)
    await conn.execute(
        "UPDATE catalog.contract_versions SET yaml_content = 'x' WHERE NOT published"
    )
    assert (
        await PostgresDataContractRepository(conn).get_version_yaml(contract_id, "2.0.0")
        == "x"
    )


@pytest.mark.parametrize(
    ("statement", "operation"),
    [
        ("DELETE FROM catalog.contract_versions WHERE NOT published", "DELETE"),
        ("TRUNCATE catalog.contract_versions CASCADE", "TRUNCATE"),
    ],
)
async def test_no_version_is_deleted_on_its_own(conn, statement, operation):
    await _versions(conn)
    with pytest.raises(asyncpg.RaiseError, match=rf"immutable \({operation}\)"):
        await conn.execute(statement)


# --- the repository ---------------------------------------------------------------

AUTHOR, OTHER = uuid.uuid4(), uuid.uuid4()


# The backend connects as one or the other, depending on the deployment.
@pytest.fixture(params=["admin", "app_user"])
async def repo(conn, request):
    await migrated(conn)
    await conn.execute(f"""
        GRANT USAGE ON SCHEMA catalog TO admin, app_user;
        GRANT ALL ON catalog.data_contracts, catalog.domains TO admin, app_user;
        SET LOCAL ROLE {request.param};
    """)
    return PostgresDataContractRepository(conn)


async def test_saving_a_draft_again_replaces_its_version(repo):
    contract_id = await _contract(repo.db, await _domain(repo.db))
    await repo.add_version(contract_id, "1.0.0", "first", AUTHOR, published=False)
    await repo.add_version(contract_id, "1.0.0", "second", OTHER, published=False)
    assert await repo.get_version_yaml(contract_id, "1.0.0") == "second"
    [version] = await repo.list_versions(contract_id)
    assert version.created_by == AUTHOR


async def test_publishing_a_version_fixes_its_text(repo):
    contract_id = await _contract(repo.db, await _domain(repo.db))
    await repo.add_version(contract_id, "1.0.0", "draft", AUTHOR, published=False)
    await repo.add_version(contract_id, "1.0.0", "approved", OTHER, published=True)
    assert await repo.get_version_yaml(contract_id, "1.0.0") == "approved"
    with pytest.raises(ContractVersionConflictError, match="1.0.0 already exists"):
        await repo.add_version(contract_id, "1.0.0", "later", OTHER, published=True)
    assert await repo.get_version_yaml(contract_id, "1.0.0") == "approved"


async def test_the_domain_of_each_published_version(repo):
    risco = await _domain(repo.db)
    published, draft = [await _contract(repo.db, risco) for _ in range(2)]
    await repo.add_version(published, "1.0.0", "a", None, published=True)
    await repo.add_version(published, "2.0.0", "b", None, published=False)
    await repo.add_version(draft, "1.0.0", "c", None, published=False)
    refs = [(published, "1.0.0"), (published, "2.0.0"), (draft, "1.0.0")]
    assert await repo.published_versions(refs) == {(published, "1.0.0"): risco}


async def test_a_baseline_keeps_whether_it_was_published(repo):
    risco = await _domain(repo.db)
    active, draft = [await _contract(repo.db, risco) for _ in range(2)]
    at = await repo.db.fetchval("SELECT now()")
    await repo.add_baseline_versions(
        [
            ContractBaseline(active, "1.0.0", "a", at, published=True),
            ContractBaseline(draft, "1.0.0", "b", at, published=False),
        ]
    )
    refs = [(active, "1.0.0"), (draft, "1.0.0")]
    assert set(await repo.published_versions(refs)) == {(active, "1.0.0")}
