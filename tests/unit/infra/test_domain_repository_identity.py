"""The domain repository's identity columns."""

import json
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

from backend.infra.repositories.domain_repository import (
    PostgresDomainRepository,
    _row_to_domain,
)

DOMAIN = uuid.uuid4()
NOW = datetime(2026, 12, 7, tzinfo=UTC)


def _db() -> MagicMock:
    db = MagicMock()
    db.execute, db.fetch, db.fetchrow = (AsyncMock() for _ in range(3))
    return db


def _row(**overrides) -> dict:
    row = {
        "id": DOMAIN,
        "name": "Risco",
        "description": "",
        "owner_id": None,
        "owner_username": "",
        "members": "[]",
        "contract_count": 0,
        "created_at": NOW,
        "updated_at": NOW,
        "databricks_identity": None,
        "identity_requested_at": None,
    }
    row.update(overrides)
    return row


async def test_set_identity_stores_json_and_reports_found():
    db = _db()
    db.execute.return_value = "UPDATE 1"
    identity = {"dev": {"client_id": "app-id-1"}}
    assert await PostgresDomainRepository(db).set_identity(DOMAIN, identity) is True
    args = db.execute.await_args.args
    assert "databricks_identity" in args[0]
    assert json.loads(args[1]) == identity
    assert args[2] == DOMAIN


async def test_set_identity_unknown_domain_false():
    db = _db()
    db.execute.return_value = "UPDATE 0"
    repo = PostgresDomainRepository(db)
    assert await repo.set_identity(DOMAIN, {"dev": {"client_id": "x"}}) is False


async def test_mark_identity_requested_writes_the_time():
    db = _db()
    await PostgresDomainRepository(db).mark_identity_requested(DOMAIN, NOW)
    args = db.execute.await_args.args
    assert "identity_requested_at" in args[0]
    assert args[1:] == (NOW, DOMAIN)


def test_row_reads_identity_from_json_text():
    domain = _row_to_domain(
        _row(
            databricks_identity='{"dev": {"client_id": "app-id-1"}}',
            identity_requested_at=NOW,
        )
    )
    assert domain.databricks_identity == {"dev": {"client_id": "app-id-1"}}
    assert domain.identity_requested_at == NOW


def test_row_without_identity_reads_none():
    domain = _row_to_domain(_row())
    assert domain.databricks_identity is None
    assert domain.identity_requested_at is None
