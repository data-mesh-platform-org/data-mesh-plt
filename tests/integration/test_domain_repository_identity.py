"""The domain repository's SQL with the identity columns, on a throwaway Postgres
(TEST_DATABASE_URL). Each test runs in a rolled-back transaction."""

from datetime import UTC, datetime

import asyncpg
import pytest

from backend.infra.repositories.domain_repository import PostgresDomainRepository
from tests.integration.odps_schema import (
    DATABASE_URL,
    requires_database,
    with_domains,
)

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
