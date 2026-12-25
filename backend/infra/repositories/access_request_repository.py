from __future__ import annotations

import json
from typing import TYPE_CHECKING

import asyncpg

from backend.domain.entities.access_request import (
    AccessRequest,
    AccessRequestView,
    GrantState,
    RunSummary,
)
from backend.domain.interfaces.access_request_repository import (
    IAccessRequestRepository,
    LiveRequestExists,
    Port,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Collection, Iterable
    from datetime import datetime

__all__ = ["LiveRequestExists", "PostgresAccessRequestRepository"]

# What a request may be created with; everything else has a default.
_CREATE_COLUMNS = (
    "product_id",
    "port_name",
    "contract_id",
    "role",
    "grantee_user_id",
    "grantee_domain_id",
    "status",
    "reason",
    "terms_version",
    "terms_accepted_at",
    "expires_at",
    "renews_id",
    "requested_by",
)
_REQUEST_FIELDS = tuple(AccessRequest.__dataclass_fields__)

_VIEW_SELECT = """
    SELECT r.*,
           p.name                          AS product_name,
           p.domain_id                     AS producing_domain_id,
           COALESCE(gu.name, gd.name, '')  AS grantee_label,
           COALESCE(ru.name, '')           AS requested_by_name,
           COALESCE(du.name, '')           AS decided_by_name
    FROM catalog.access_requests r
    JOIN catalog.data_products p   ON p.id = r.product_id
    LEFT JOIN iam.users gu         ON gu.id = r.grantee_user_id
    LEFT JOIN catalog.domains gd   ON gd.id = r.grantee_domain_id
    LEFT JOIN iam.users ru         ON ru.id = r.requested_by
    LEFT JOIN iam.users du         ON du.id = r.decided_by
"""

# Approved wins over a pending renewal.
_STATUS = {True: "approved", False: "pending"}

_STATE_COLUMNS = (
    "product_id, port_name, environment, securable, principal, result, detail,"
    " updated_at"
)


def _request(row) -> AccessRequest:
    return AccessRequest(**{name: row[name] for name in _REQUEST_FIELDS})


def _view(row) -> AccessRequestView:
    return AccessRequestView(
        **{name: row[name] for name in AccessRequestView.__dataclass_fields__}
    )


def _ports(rows) -> list[Port]:
    return list(dict.fromkeys((r["product_id"], r["port_name"]) for r in rows))


def _state(row) -> GrantState:
    return GrantState(*(row[name] for name in GrantState._fields))


def _run(row) -> RunSummary:
    unmanaged = row["unmanaged"]
    return RunSummary(
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        dry_run=row["dry_run"],
        forced=row["forced"],
        stopped=row["stopped"],
        stop_reason=row["stop_reason"],
        added=row["added"],
        removed=row["removed"],
        waiting=row["waiting"],
        errors=row["errors"],
        unmanaged=json.loads(unmanaged) if isinstance(unmanaged, str) else unmanaged,
    )


class PostgresAccessRequestRepository(IAccessRequestRepository):
    def __init__(self, db):
        self.db = db

    async def create(self, **fields) -> AccessRequest:
        unknown = sorted(set(fields) - set(_CREATE_COLUMNS))
        if unknown:
            raise TypeError(f"Not a column of a new request: {', '.join(unknown)}")
        fields = {"status": "pending"} | fields
        columns = [c for c in _CREATE_COLUMNS if c in fields]
        placeholders = ", ".join(f"${i}" for i in range(1, len(columns) + 1))
        try:
            row = await self.db.fetchrow(
                f"INSERT INTO catalog.access_requests ({', '.join(columns)})"
                f" VALUES ({placeholders}) RETURNING *;",
                *(fields[c] for c in columns),
            )
        except asyncpg.UniqueViolationError as e:
            if e.constraint_name == "access_requests_live":
                raise LiveRequestExists() from None
            raise
        return _request(row)

    async def get(self, id: uuid.UUID) -> AccessRequestView | None:
        row = await self.db.fetchrow(f"{_VIEW_SELECT} WHERE r.id = $1;", id)
        return _view(row) if row else None

    async def list_pending_for_domains(
        self, domain_ids: Collection[uuid.UUID]
    ) -> list[AccessRequestView]:
        rows = await self.db.fetch(
            f"{_VIEW_SELECT} WHERE r.status = 'pending' AND p.domain_id = ANY($1)"
            " ORDER BY r.created_at;",
            list(domain_ids),
        )
        return [_view(r) for r in rows]

    async def list_for_user(
        self, user_id: uuid.UUID, domain_ids: Collection[uuid.UUID]
    ) -> list[AccessRequestView]:
        rows = await self.db.fetch(
            f"{_VIEW_SELECT}"
            " WHERE r.requested_by = $1 OR r.grantee_user_id = $1"
            "    OR r.grantee_domain_id = ANY($2)"
            " ORDER BY r.created_at DESC;",
            user_id,
            list(domain_ids),
        )
        return [_view(r) for r in rows]

    async def list_for_product(self, product_id: uuid.UUID) -> list[AccessRequestView]:
        rows = await self.db.fetch(
            f"{_VIEW_SELECT} WHERE r.product_id = $1 ORDER BY r.created_at DESC;",
            product_id,
        )
        return [_view(r) for r in rows]

    async def approved(
        self, product_ids: Collection[uuid.UUID] | None = None
    ) -> list[AccessRequest]:
        rows = await self.db.fetch(
            "SELECT * FROM catalog.access_requests"
            " WHERE status = 'approved'"
            "   AND ($1::uuid[] IS NULL OR product_id = ANY($1))"
            " ORDER BY created_at;",
            None if product_ids is None else list(product_ids),
        )
        return [_request(r) for r in rows]

    async def ended(self) -> list[AccessRequest]:
        rows = await self.db.fetch(
            """
            SELECT * FROM catalog.access_requests r
            WHERE r.status IN ('expired', 'revoked')
              AND NOT EXISTS (
                SELECT 1 FROM catalog.access_requests a
                WHERE a.status = 'approved'
                  AND a.product_id = r.product_id AND a.port_name = r.port_name
                  AND a.grantee_user_id IS NOT DISTINCT FROM r.grantee_user_id
                  AND a.grantee_domain_id IS NOT DISTINCT FROM r.grantee_domain_id
              )
            ORDER BY r.created_at;
            """
        )
        return [_request(r) for r in rows]

    async def transition(
        self,
        id: uuid.UUID,
        frm: str,
        to: str,
        actor_id: uuid.UUID | None,
        note: str = "",
        expires_at: datetime | None = None,
    ) -> AccessRequest | None:
        async with self.db.transaction():
            # The row lock makes a concurrent decision wait, then find the
            # request no longer `frm`.
            found = await self.db.fetchrow(
                "SELECT renews_id FROM catalog.access_requests"
                " WHERE id = $1 AND status = $2 FOR UPDATE;",
                id,
                frm,
            )
            if found is None:
                return None
            if to == "approved" and found["renews_id"] is not None:
                # First, so the grantee never holds two approved requests.
                await self.db.execute(
                    "UPDATE catalog.access_requests"
                    " SET status = 'expired', decided_at = now()"
                    " WHERE id = $1 AND status = 'approved';",
                    found["renews_id"],
                )
            row = await self.db.fetchrow(
                """
                UPDATE catalog.access_requests
                SET status = $2,
                    decided_by = $3,
                    decided_at = now(),
                    decision_note = CASE WHEN $4 = '' THEN decision_note ELSE $4 END,
                    expires_at = CASE WHEN $2 = 'approved' THEN $5 ELSE expires_at END
                WHERE id = $1
                RETURNING *;
                """,
                id,
                to,
                actor_id,
                note,
                expires_at,
            )
        return _request(row)

    async def expire_due(self, now: datetime) -> list[Port]:
        rows = await self.db.fetch(
            "UPDATE catalog.access_requests SET status = 'expired', decided_at = $1"
            " WHERE status = 'approved' AND expires_at IS NOT NULL"
            "   AND expires_at <= $1"
            " RETURNING product_id, port_name;",
            now,
        )
        return _ports(rows)

    async def revoke_for(
        self,
        *,
        user_id: uuid.UUID | None = None,
        domain_id: uuid.UUID | None = None,
        product_port: Port | None = None,
        reason: str,
    ) -> list[Port]:
        bases = [b for b in (user_id, domain_id, product_port) if b is not None]
        if len(bases) != 1:
            raise ValueError("Revoke for exactly one of a user, a domain or a port")
        if user_id is not None:
            where, args = "grantee_user_id = $2", [user_id]
        elif domain_id is not None:
            where, args = "grantee_domain_id = $2", [domain_id]
        else:
            where, args = "product_id = $2 AND port_name = $3", list(product_port)
        rows = await self.db.fetch(
            "UPDATE catalog.access_requests"
            " SET status = CASE status WHEN 'pending' THEN 'cancelled'"
            "                          ELSE 'revoked' END,"
            "     decided_by = NULL, decided_at = now(), decision_note = $1"
            f" WHERE status IN ('pending', 'approved') AND {where}"
            " RETURNING product_id, port_name;",
            reason,
            *args,
        )
        return _ports(rows)

    async def access_summary(
        self,
        user_id: uuid.UUID | None,
        domain_ids: Collection[uuid.UUID],
        product_ids: Collection[uuid.UUID],
    ) -> dict[Port, str]:
        rows = await self.db.fetch(
            """
            SELECT product_id, port_name, bool_or(status = 'approved') AS approved
            FROM catalog.access_requests
            WHERE product_id = ANY($3) AND status IN ('pending', 'approved')
              AND (grantee_user_id = $1 OR grantee_domain_id = ANY($2))
            GROUP BY product_id, port_name;
            """,
            user_id,
            list(domain_ids),
            list(product_ids),
        )
        return {(r["product_id"], r["port_name"]): _STATUS[r["approved"]] for r in rows}

    async def domain_access(
        self,
        domain_ids: Collection[uuid.UUID],
        product_ids: Collection[uuid.UUID],
    ) -> dict[tuple[uuid.UUID, uuid.UUID, str], str]:
        rows = await self.db.fetch(
            """
            SELECT grantee_domain_id, product_id, port_name,
                   bool_or(status = 'approved') AS approved
            FROM catalog.access_requests
            WHERE grantee_domain_id = ANY($1) AND product_id = ANY($2)
              AND status IN ('pending', 'approved')
            GROUP BY grantee_domain_id, product_id, port_name;
            """,
            list(domain_ids),
            list(product_ids),
        )
        return {
            (r["grantee_domain_id"], r["product_id"], r["port_name"]): _STATUS[
                r["approved"]
            ]
            for r in rows
        }

    async def record_states(
        self, rows: Iterable[GrantState], ports: Collection[Port] = ()
    ) -> None:
        rows = list(rows)
        async with self.db.transaction():
            if ports:
                await self.db.execute(
                    "DELETE FROM catalog.access_grant_state s"
                    " USING unnest($1::uuid[], $2::text[]) AS p(product_id, port_name)"
                    " WHERE s.product_id = p.product_id"
                    "   AND s.port_name = p.port_name;",
                    [p for p, _ in ports],
                    [n for _, n in ports],
                )
            if not rows:
                return
            await self.db.execute(
                f"""
                INSERT INTO catalog.access_grant_state ({_STATE_COLUMNS})
                SELECT product_id, port_name, environment, securable, principal,
                       result, detail, COALESCE(updated_at, now())
                FROM unnest($1::uuid[], $2::text[], $3::text[], $4::text[],
                            $5::text[], $6::text[], $7::text[], $8::timestamptz[])
                     AS s({_STATE_COLUMNS})
                ON CONFLICT (product_id, port_name, environment, securable, principal)
                DO UPDATE SET result = EXCLUDED.result, detail = EXCLUDED.detail,
                              updated_at = EXCLUDED.updated_at;
                """,
                *([getattr(r, name) for r in rows] for name in GrantState._fields),
            )

    async def states_for_product(self, product_id: uuid.UUID) -> list[GrantState]:
        return await self.states_for_products([product_id])

    async def states_for_products(
        self, product_ids: Collection[uuid.UUID]
    ) -> list[GrantState]:
        rows = await self.db.fetch(
            f"SELECT {_STATE_COLUMNS} FROM catalog.access_grant_state"
            " WHERE product_id = ANY($1)"
            " ORDER BY port_name, environment, securable, principal;",
            list(product_ids),
        )
        return [_state(r) for r in rows]

    async def record_run(self, summary: RunSummary) -> None:
        await self.db.execute(
            """
            INSERT INTO catalog.access_reconcile_runs
                (started_at, finished_at, dry_run, forced, stopped, stop_reason,
                 added, removed, waiting, errors, unmanaged)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb);
            """,
            summary.started_at,
            summary.finished_at,
            summary.dry_run,
            summary.forced,
            summary.stopped,
            summary.stop_reason,
            summary.added,
            summary.removed,
            summary.waiting,
            summary.errors,
            json.dumps(summary.unmanaged),
        )

    async def latest_run(self) -> RunSummary | None:
        row = await self.db.fetchrow(
            "SELECT * FROM catalog.access_reconcile_runs"
            " ORDER BY started_at DESC LIMIT 1;"
        )
        return _run(row) if row else None
