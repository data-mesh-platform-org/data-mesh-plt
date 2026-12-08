"""The domain repository's SQL with the identity columns, on a throwaway Postgres
(TEST_DATABASE_URL). Each test runs in a rolled-back transaction."""

from datetime import UTC, datetime

import asyncpg
import pytest

from backend.infra.repositories.domain_repository import PostgresDomainRepository
from tests.integration.odps_schema import (
    DATABASE_URL,
    before_plan_1,
    requires_database,
    run_domain_identity,
)

pytestmark = requires_database

# The domain columns and tables the repository's rich SELECT joins, as the
# earlier migrations leave them.
_DOMAIN_DDL = """
CREATE SCHEMA IF NOT EXISTS iam;
CREATE TABLE iam.users (
    id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL
);
ALTER TABLE catalog.domains
    ADD COLUMN description TEXT NOT NULL DEFAULT '',
    ADD COLUMN owner_id UUID REFERENCES iam.users(id),
    ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE TABLE catalog.domain_members (
    domain_id UUID NOT NULL REFERENCES catalog.domains(id) ON DELETE CASCADE,
    user_id   UUID NOT NULL REFERENCES iam.users(id) ON DELETE CASCADE,
    role      TEXT NOT NULL DEFAULT 'member',
    PRIMARY KEY (domain_id, user_id)
);
"""


@pytest.fixture
async def repo():
    conn = await asyncpg.connect(DATABASE_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        await before_plan_1(conn)
        await conn.execute(_DOMAIN_DDL)
        await run_domain_identity(conn)
        yield PostgresDomainRepository(conn)
    finally:
        await tx.rollback()
        await conn.close()


async def test_a_new_domain_has_no_identity(repo):
    domain = await repo.create("Risco", "Credit risk", None)
    assert (domain.databricks_identity, domain.identity_requested_at) == (None, None)


async def test_identity_and_request_time_read_back_in_list_and_get(repo):
    domain = await repo.create("Risco", "", None)
    requested = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    await repo.mark_identity_requested(domain.id, requested)
    assert await repo.set_identity(domain.id, {"dev": {"client_id": "app-1"}})
    for read in (await repo.get_by_id(domain.id), (await repo.list())[0]):
        assert read.databricks_identity == {"dev": {"client_id": "app-1"}}
        assert read.identity_requested_at == requested


async def test_set_identity_of_an_unknown_domain_is_false(repo):
    import uuid

    assert await repo.set_identity(uuid.uuid4(), {"dev": {"client_id": "x"}}) is False
