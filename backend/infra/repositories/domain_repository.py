from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING

import asyncpg

from backend.domain.entities.domain import Domain, DomainMember, RemovedDomain
from backend.domain.interfaces.domain_repository import (
    AlreadyMember,
    IDomainRepository,
    UnknownUser,
)
from backend.domain.naming import snake
from backend.domain.value_objects.domain_role import DomainRole

if TYPE_CHECKING:
    from contextlib import AbstractAsyncContextManager
    from datetime import datetime

# Members and contracts are counted apart, never joined together: a join would
# repeat each member once per contract of the domain.
_RICH_SELECT = """
    SELECT
        d.id,
        d.name,
        d.description,
        d.created_at,
        d.updated_at,
        d.databricks_identity,
        d.identity_requested_at,
        d.schema_name,
        (
            SELECT COUNT(*)::int
            FROM catalog.data_contracts dc
            WHERE dc.domain_id = d.id
        ) AS contract_count,
        (
            SELECT COALESCE(
                json_agg(
                    json_build_object(
                        'user_id',  dm.user_id,
                        'username', mu.name,
                        'role',     dm.role
                    )
                    ORDER BY mu.name, dm.user_id
                ),
                '[]'::json
            )
            FROM catalog.domain_members dm
            JOIN iam.users mu ON mu.id = dm.user_id
            WHERE dm.domain_id = d.id
        ) AS members
    FROM catalog.domains d
"""


def _row_to_domain(row) -> Domain:
    raw = row["members"]
    members_data = json.loads(raw) if isinstance(raw, str) else raw or []
    members = [
        DomainMember(
            user_id=uuid.UUID(str(m["user_id"])),
            username=m["username"],
            role=DomainRole(m["role"]),
        )
        for m in members_data
    ]
    return Domain(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        members=members,
        contract_count=row["contract_count"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        databricks_identity=_json_or_none(row["databricks_identity"]),
        identity_requested_at=row["identity_requested_at"],
        schema_name=row["schema_name"],
    )


def _json_or_none(raw) -> dict | None:
    if raw is None:
        return None
    return json.loads(raw) if isinstance(raw, str) else raw


class PostgresDomainRepository(IDomainRepository):
    def __init__(self, db):
        self.db = db

    def transaction(self) -> AbstractAsyncContextManager:
        return self.db.transaction()

    async def lock_roles(
        self, domain_id: uuid.UUID
    ) -> dict[uuid.UUID, DomainRole] | None:
        # The domain's row stands for all its memberships. The roles are read by a
        # second statement: the first one's snapshot is from before it waited.
        # NO KEY: adding a contract or a product to the domain does not wait.
        locked = await self.db.fetchval(
            "SELECT id FROM catalog.domains WHERE id = $1 FOR NO KEY UPDATE;",
            domain_id,
        )
        if locked is None:
            return None
        rows = await self.db.fetch(
            "SELECT user_id, role FROM catalog.domain_members WHERE domain_id = $1;",
            domain_id,
        )
        return {row["user_id"]: DomainRole(row["role"]) for row in rows}

    async def create(
        self, name: str, description: str, owner_id: uuid.UUID | None
    ) -> Domain:
        async with self.db.transaction():
            row = await self.db.fetchrow(
                """
                INSERT INTO catalog.domains (name, description, schema_name)
                VALUES ($1, $2, $3)
                RETURNING id;
                """,
                name,
                description,
                snake(name),
            )
            if owner_id is not None:
                await self.add_member(row["id"], owner_id, DomainRole.OWNER)
            return await self._get_rich(row["id"])

    async def get_by_id(self, domain_id: uuid.UUID) -> Domain | None:
        return await self._get_rich(domain_id)

    async def find_by_name(self, name: str) -> Domain | None:
        row = await self.db.fetchrow(
            "SELECT id FROM catalog.domains WHERE name = $1;",
            name,
        )
        if row is None:
            return None
        return await self._get_rich(row["id"])

    async def list(self) -> list[Domain]:
        rows = await self.db.fetch(_RICH_SELECT + " ORDER BY d.name;")
        return [_row_to_domain(r) for r in rows]

    async def update(
        self,
        domain_id: uuid.UUID,
        name: str | None,
        description: str | None,
    ) -> Domain | None:
        existing = await self.db.fetchrow(
            "SELECT id FROM catalog.domains WHERE id = $1;",
            domain_id,
        )
        if not existing:
            return None
        if name is not None:
            await self.db.execute(
                "UPDATE catalog.domains"
                " SET name = $1, updated_at = now() WHERE id = $2;",
                name,
                domain_id,
            )
        if description is not None:
            await self.db.execute(
                "UPDATE catalog.domains"
                " SET description = $1, updated_at = now() WHERE id = $2;",
                description,
                domain_id,
            )
        return await self._get_rich(domain_id)

    async def delete(self, domain_id: uuid.UUID, removed_by: uuid.UUID) -> bool:
        # One statement: a deletion nothing recorded would leave the domain's
        # principal in Databricks and block the identity workflow.
        try:
            result = await self.db.execute(
                """
                WITH gone AS (
                    DELETE FROM catalog.domains WHERE id = $1
                    RETURNING id, name, schema_name
                )
                INSERT INTO catalog.removed_domains
                    (id, name, schema_name, removed_by)
                SELECT id, name, schema_name, $2 FROM gone;
                """,
                domain_id,
                removed_by,
            )
            return result != "INSERT 0 0"
        except asyncpg.ForeignKeyViolationError:
            raise ValueError(
                "Cannot delete this domain because data contracts or data"
                " products still use it. Move or remove them first."
            ) from None

    async def list_removed(self) -> list[RemovedDomain]:
        rows = await self.db.fetch(
            "SELECT id, name, schema_name FROM catalog.removed_domains"
            " WHERE cleared_at IS NULL ORDER BY removed_at, id;"
        )
        return [RemovedDomain(r["id"], r["name"], r["schema_name"]) for r in rows]

    async def record_removal(
        self, domain_id: uuid.UUID, cleared: bool, holds: list[str]
    ) -> bool:
        result = await self.db.execute(
            """
            UPDATE catalog.removed_domains
            SET holds = $2::jsonb,
                cleared_at = CASE WHEN $3 THEN COALESCE(cleared_at, now()) END
            WHERE id = $1;
            """,
            domain_id,
            json.dumps(holds),
            cleared,
        )
        return result != "UPDATE 0"

    async def add_member(
        self, domain_id: uuid.UUID, user_id: uuid.UUID, role: DomainRole
    ) -> DomainMember:
        try:
            added = await self.db.fetchrow(
                """
                INSERT INTO catalog.domain_members (domain_id, user_id, role)
                VALUES ($1, $2, $3)
                ON CONFLICT (domain_id, user_id) DO NOTHING
                RETURNING user_id;
                """,
                domain_id,
                user_id,
                role,
            )
        except asyncpg.ForeignKeyViolationError:
            raise UnknownUser() from None
        if added is None:
            raise AlreadyMember()
        row = await self.db.fetchrow(
            "SELECT name FROM iam.users WHERE id = $1;",
            user_id,
        )
        return DomainMember(
            user_id=user_id, username=row["name"] if row else "", role=role
        )

    async def update_member_role(
        self, domain_id: uuid.UUID, user_id: uuid.UUID, role: DomainRole
    ) -> DomainMember | None:
        result = await self.db.execute(
            """
            UPDATE catalog.domain_members
            SET role = $1
            WHERE domain_id = $2 AND user_id = $3;
            """,
            role,
            domain_id,
            user_id,
        )
        if result == "UPDATE 0":
            return None
        row = await self.db.fetchrow(
            "SELECT name FROM iam.users WHERE id = $1;",
            user_id,
        )
        return DomainMember(
            user_id=user_id, username=row["name"] if row else "", role=role
        )

    async def remove_member(self, domain_id: uuid.UUID, user_id: uuid.UUID) -> None:
        await self.db.execute(
            "DELETE FROM catalog.domain_members WHERE domain_id = $1 AND user_id = $2;",
            domain_id,
            user_id,
        )

    async def is_member(self, domain_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        row = await self.db.fetchrow(
            "SELECT 1 FROM catalog.domain_members"
            " WHERE domain_id = $1 AND user_id = $2;",
            domain_id,
            user_id,
        )
        return row is not None

    async def set_identity(self, domain_id: uuid.UUID, identity: dict) -> bool:
        result = await self.db.execute(
            "UPDATE catalog.domains SET databricks_identity = $1::jsonb WHERE id = $2;",
            json.dumps(identity),
            domain_id,
        )
        return result != "UPDATE 0"

    async def mark_identity_requested(self, domain_id: uuid.UUID, at: datetime) -> None:
        await self.db.execute(
            "UPDATE catalog.domains SET identity_requested_at = $1 WHERE id = $2;",
            at,
            domain_id,
        )

    async def _get_rich(self, domain_id: uuid.UUID) -> Domain | None:
        row = await self.db.fetchrow(_RICH_SELECT + " WHERE d.id = $1;", domain_id)
        return _row_to_domain(row) if row else None
