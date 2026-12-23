"""The name each domain's schemas take in Unity Catalog, on a throwaway Postgres
(TEST_DATABASE_URL). Each test runs in a rolled-back transaction."""

import asyncpg
import pytest

from backend.domain.entities.domain import RemovedDomain
from backend.domain.naming import snake
from backend.infra.repositories.domain_repository import PostgresDomainRepository
from tests.integration.odps_schema import (
    DATABASE_URL,
    DOMAIN_SCHEMAS_SQL,
    requires_database,
    run_domain_schemas,
    run_removed_domains,
    with_people,
)

pytestmark = requires_database


@pytest.fixture
async def conn():
    """The schema just before the migration."""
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
async def repo(conn):
    await run_domain_schemas(conn)
    return PostgresDomainRepository(conn)


async def test_existing_domains_are_named_as_new_ones_are(conn):
    names = [
        "Riscos",
        "Exposição de Crédito",
        "  Cartões & Débito!  ",
        "ＡＢＣ",  # full-width letters
        "Ação №5",
        "İstanbul",
        "Straße_1",
    ]
    await conn.executemany(
        "INSERT INTO catalog.domains (name) VALUES ($1)", [(n,) for n in names]
    )
    await run_domain_schemas(conn)
    rows = await conn.fetch("SELECT name, schema_name FROM catalog.domains")
    assert {r["name"]: r["schema_name"] for r in rows} == {n: snake(n) for n in names}


async def test_two_domains_that_would_share_schemas_stop_the_migration(conn):
    await conn.execute(
        "INSERT INTO catalog.domains (name) VALUES ('Coração'), ('Coracao')"
    )
    with pytest.raises(asyncpg.UniqueViolationError):
        await run_domain_schemas(conn)


async def test_a_domain_deleted_before_has_no_schema_name(conn):
    domain = await conn.fetchval(
        "INSERT INTO catalog.removed_domains (id, name)"
        " VALUES (gen_random_uuid(), 'Riscos') RETURNING id"
    )
    await run_domain_schemas(conn)
    assert await PostgresDomainRepository(conn).list_removed() == [
        RemovedDomain(domain, "Riscos", None)
    ]


async def test_a_new_domain_gets_its_schema_name(repo):
    created = await repo.create("Exposição de Crédito", "", None)
    for read in (created, await repo.get_by_id(created.id), (await repo.list())[0]):
        assert read.schema_name == "exposicao_de_credito"


async def test_renaming_a_domain_keeps_its_schema_name(repo):
    domain = await repo.create("Riscos", "", None)
    renamed = await repo.update(domain.id, "Crédito", None)
    assert (renamed.name, renamed.schema_name) == ("Crédito", "riscos")


async def test_a_renamed_domain_is_recorded_with_the_schemas_it_has(conn, repo):
    admin = await conn.fetchval(
        "INSERT INTO iam.users (name, email) VALUES ('Ana', 'ana@example.com')"
        " RETURNING id"
    )
    domain = await repo.create("Riscos", "", None)
    await repo.update(domain.id, "Crédito", None)
    await repo.delete(domain.id, admin)
    assert await repo.list_removed() == [RemovedDomain(domain.id, "Crédito", "riscos")]


async def test_the_rollback_drops_the_columns(conn, repo):
    text = DOMAIN_SCHEMAS_SQL.read_text(encoding="utf-8")
    tail = text.split("-- ROLLBACK", 1)[1].splitlines()[1:]
    await conn.execute(
        "\n".join(line.removeprefix("-- ") for line in tail if line.strip())
    )
    assert not await conn.fetch(
        "SELECT 1 FROM information_schema.columns"
        " WHERE table_schema = 'catalog' AND column_name = 'schema_name'"
    )
