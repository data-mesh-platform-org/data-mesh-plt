"""Keep Unity Catalog in step with who may read each output port.

Who may read: the grantees of approved requests, and every member of the
producing domain. What they read: the port's tables at its pinned contract
version, in every environment where a location is known, when the port may open
them (table_trust). A pass computes the desired grants, reads the actual ones,
and applies the difference, touching only `SELECT` on tables and `USE_SCHEMA` on
schemas of principals the platform manages. It records, per principal and table,
what it found.

A full pass first expires approved requests past their expiry, and stops without
applying anything when it would remove more than its limits allow: a bug that
empties the desired state must not revoke everyone. What a request gave until it
expired or was revoked does not count: that removal was decided. A pass scoped to
one product or port (a decision) is exempt: its removals are the decision itself.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from backend.domain.entities.access_request import GrantState, RunSummary
from backend.infra.databricks_client import DatabricksError
from backend.infra.unity_catalog_grants import UnknownPrincipal
from backend.use_cases.data_access.port_snapshots import output_snapshots
from backend.use_cases.data_access.principals import (
    databricks_principal,
    domain_principal,
)
from backend.use_cases.data_access.reconcile_core import (
    Changes,
    Grant,
    Securable,
    desired_grants,
    diff,
    managed_grants,
    schema_of,
    stop_reason,
)
from backend.use_cases.data_access.table_trust import NO_REPOSITORY, TableTrust
from backend.use_cases.data_product.locations import (
    TARGETS,
    output_tables,
    snapshot,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Collection, Iterable
    from datetime import datetime

    from backend.domain.entities.access_request import AccessRequest
    from backend.domain.entities.data_product import DataProduct
    from backend.domain.entities.domain import Domain
    from backend.domain.entities.user import User
    from backend.infra.unity_catalog_grants import UnityCatalogGrants

logger = logging.getLogger(__name__)

NOT_CONFIGURED = "Databricks is not configured"
# Unity Catalog calls in flight at once.
_CONCURRENCY = 8

Port = tuple["uuid.UUID", str]


@dataclass(frozen=True)
class Scope:
    """One product, or one of its ports. `gone`: the product is being deleted, so
    nothing of it is desired anymore and every grant on its tables goes."""

    product_id: uuid.UUID
    port_name: str | None = None
    gone: bool = False

    def covers(self, product_id: uuid.UUID, port_name: str) -> bool:
        return product_id == self.product_id and self.port_name in (None, port_name)


@dataclass(frozen=True)
class _Need:
    """Someone who should read a table of a port in an environment. `principal`
    is None for a domain with no principal there; `label` names them."""

    product_id: uuid.UUID
    port_name: str
    environment: str
    table: str
    principal: str | None
    label: str


class _Failed:
    """A securable Unity Catalog answered with an error."""

    def __init__(self, error: Exception) -> None:
        self.detail = str(error)


def _withheld(
    product_id: uuid.UUID, port_name: str, env: str, principal: str, detail: str
) -> GrantState:
    """The row of someone the port cannot open a table to. It names no table: no
    pass may read, or report the grants of, one that can be another domain's."""
    if detail == NO_REPOSITORY:
        result = "waiting_for_table"
    else:
        # The reason is the contract's, the same in every environment.
        result, env = "error", ""
    return GrantState(product_id, port_name, env, "", principal, result, detail)


def _change(action: str, grant: Grant) -> dict[str, str]:
    return {
        "action": action,
        "securable": grant.securable.full_name,
        "principal": grant.principal,
        "privilege": grant.privilege,
    }


def _as_dict(grant: Grant) -> dict[str, str]:
    return {
        "securable": grant.securable.full_name,
        "principal": grant.principal,
        "privilege": grant.privilege,
    }


class ReconcileAccess:
    def __init__(
        self,
        requests,
        products,
        contracts,
        domains,
        users,
        grants: UnityCatalogGrants | None,
        now: Callable[[], datetime],
        max_ratio: float,
        max_count: int,
    ) -> None:
        self._requests = requests
        self._products = products
        self._contracts = contracts
        self._domains = domains
        self._users = users
        self._grants = grants
        self._now = now
        self._max_ratio = max_ratio
        self._max_count = max_count

    async def run(
        self,
        scope: Scope | None = None,
        *,
        dry_run: bool = False,
        force: bool = False,
        retired: Collection[str] = (),
    ) -> RunSummary:
        """`retired` names principals the platform managed until now, as a
        person's email before it changed: no one manages them any more, so
        without them their grants would be left behind as someone else's."""
        summary = RunSummary(started_at=self._now(), dry_run=dry_run, forced=force)
        if self._grants is None:
            summary.stopped, summary.stop_reason = True, NOT_CONFIGURED
            summary.finished_at = self._now()
            return summary
        full = scope is None
        if full and not dry_run:
            await self._requests.expire_due(summary.started_at)

        needs, withheld, managed, products = await self._desired()
        managed |= set(retired)
        covers = scope.covers if scope else (lambda _product, _port: True)
        in_scope = [n for n in needs if covers(n.product_id, n.port_name)]
        withheld = [w for w in withheld if covers(w.product_id, w.port_name)]
        product_ids = [p.id for p in products if not scope or p.id == scope.product_id]
        # What earlier passes granted: a table the port no longer has is read too,
        # so its grants go.
        previous = [
            s
            for s in await self._requests.states_for_products(product_ids)
            if covers(s.product_id, s.port_name)
        ]
        ports = {(r.product_id, r.port_name) for r in [*in_scope, *withheld, *previous]}
        if scope:
            ports |= {
                (p.id, port.name)
                for p in products
                if p.id == scope.product_id
                for port in p.output_ports
                if covers(p.id, port.name)
            }
        tables_of: dict[uuid.UUID, set[str]] = defaultdict(set)
        for n in in_scope:
            tables_of[n.product_id].add(n.table)
        for s in previous:
            # A failure recorded after a decision names no table.
            if s.securable.count(".") == 2:
                tables_of[s.product_id].add(s.securable)

        actual = await self._read(tables_of)
        if scope and scope.gone:
            needs = [n for n in needs if n.product_id != scope.product_id]
        desired = self._desired_on(needs, actual)
        found = {
            Grant(securable, principal, privilege)
            for securable, result in actual.items()
            if isinstance(result, set)
            for principal, privilege in result
        }
        changes = diff(desired, found, managed)
        if full and not force:
            decided = changes.remove & await self._ended_grants(previous)
            reason = stop_reason(
                replace(changes, remove=changes.remove - decided),
                len(managed_grants(found, managed) - decided),
                self._max_ratio,
                self._max_count,
            )
            if reason:
                summary.stopped, summary.stop_reason = True, reason
        summary.unmanaged = self._unmanaged(changes, tables_of)
        summary.errors = sum(isinstance(r, _Failed) for r in actual.values())

        outcome: dict[Securable, Any] = dict(actual)
        if dry_run:
            summary.changes = [
                *(_change("add", g) for g in sorted(changes.add)),
                *(_change("remove", g) for g in sorted(changes.remove)),
            ]
            summary.added, summary.removed = len(changes.add), len(changes.remove)
        elif not summary.stopped:
            await self._apply(changes, outcome, summary)

        rows = self._states(in_scope, outcome) + withheld
        rows += self._unfinished(previous, rows, outcome)
        summary.waiting = sum(r.result == "waiting_for_table" for r in rows)
        if not dry_run and not summary.stopped:
            await self._requests.record_states(rows, ports=sorted(ports))
        summary.finished_at = self._now()
        if full or dry_run:
            await self._requests.record_run(summary)
        return summary

    # --- desired state -----------------------------------------------------------

    async def _desired(
        self,
    ) -> tuple[list[_Need], list[GrantState], set[str], list[DataProduct]]:
        """Every product's needs, and the rows of what its ports may not open: the
        full desired state costs a handful of queries, and a scoped pass needs it
        too, since a schema can be shared by several ports."""
        products = await self._products.list()
        users = {u.id: u for u in await self._users.list()}
        domains = {d.id: d for d in await self._domains.list()}
        approved = await self._requests.approved()
        snapshots = await output_snapshots(products, self._contracts)
        published = await self._contracts.published_versions(list(snapshots))
        trust = TableTrust(
            products,
            published,
            [*domains.values(), *await self._domains.list_removed()],
        )
        managed = {databricks_principal(u) for u in users.values()} | {
            principal
            for d in domains.values()
            for env in TARGETS
            if (principal := domain_principal(d, env))
        }
        by_port: dict[Port, list[AccessRequest]] = defaultdict(list)
        for request in approved:
            by_port[(request.product_id, request.port_name)].append(request)
        needs: dict[_Need, None] = {}
        withheld: dict[tuple, GrantState] = {}
        for product in products:
            for found in self._needs_of(
                product, snapshots, trust, by_port, users, domains
            ):
                if isinstance(found, _Need):
                    needs.setdefault(found)
                else:
                    withheld.setdefault(found[:5], found)
        return list(needs), list(withheld.values()), managed, products

    @staticmethod
    def _needs_of(
        product: DataProduct,
        snapshots,
        trust: TableTrust,
        by_port: dict[Port, list[AccessRequest]],
        users: dict[uuid.UUID, User],
        domains: dict[uuid.UUID, Domain],
    ) -> Iterable[_Need | GrantState]:
        producing = domains.get(product.domain_id)
        members = [users[m.user_id] for m in (producing.members if producing else [])]
        tables = output_tables(product, snapshots)
        for port in product.output_ports:
            if port.contract_id is None:
                continue
            requests = by_port.get((product.id, port.name), [])
            people = members + [
                users[r.grantee_user_id] for r in requests if r.grantee_user_id in users
            ]
            grantee_domains = [
                domains[r.grantee_domain_id]
                for r in requests
                if r.grantee_domain_id in domains
            ]
            for table in tables.get(port.name, []):
                for env in TARGETS:
                    location = table.locations.get(env)
                    if not location:
                        continue
                    detail = trust.withheld(
                        product, port, snapshot(port, snapshots), env, location
                    )
                    readers = [(p, p) for p in map(databricks_principal, people)] + [
                        (domain_principal(d, env), d.name) for d in grantee_domains
                    ]
                    for principal, label in readers:
                        if detail is None:
                            yield _Need(
                                product.id, port.name, env, location, principal, label
                            )
                        else:
                            yield _withheld(
                                product.id, port.name, env, principal or label, detail
                            )

    async def _ended_grants(self, previous: Iterable[GrantState]) -> set[Grant]:
        """What earlier passes granted through requests that have ended since. Read
        from the requests, not from what this pass expired: a removal that failed,
        or a pass that stopped, is still a decision on the next one."""
        users = {u.id: u for u in await self._users.list()}
        domains = {d.id: d for d in await self._domains.list()}
        ended = set()
        for request in await self._requests.ended():
            user = users.get(request.grantee_user_id)
            domain = domains.get(request.grantee_domain_id)
            for env in TARGETS:
                if user:
                    principal = databricks_principal(user)
                elif domain:
                    principal = domain_principal(domain, env)
                else:
                    continue
                ended.add((request.product_id, request.port_name, env, principal))
        return {
            grant
            for s in previous
            if (s.product_id, s.port_name, s.environment, s.principal) in ended
            for grant in desired_grants([s.securable], [s.principal])
        }

    @staticmethod
    def _desired_on(needs: list[_Need], actual: dict) -> set[Grant]:
        """The desired grants on the securables read: `USE_SCHEMA` for every need
        on a table of that schema, whichever port it comes from."""
        desired = set()
        for need in needs:
            if need.principal is None:
                continue
            table = Securable("table", need.table)
            schema = Securable("schema", schema_of(need.table))
            if isinstance(actual.get(table), set):
                desired.add(Grant(table, need.principal, "SELECT"))
            if isinstance(actual.get(schema), set):
                desired.add(Grant(schema, need.principal, "USE_SCHEMA"))
        return desired

    # --- Unity Catalog -----------------------------------------------------------

    async def _read(self, tables_of: dict[uuid.UUID, set[str]]) -> dict:
        """Each table's, schema's and catalog's grants: a set, None when the
        securable does not exist, or _Failed."""
        tables = {t for names in tables_of.values() for t in names}
        securables = (
            {Securable("table", t) for t in tables}
            | {Securable("schema", schema_of(t)) for t in tables}
            | {Securable("catalog", t.split(".", 1)[0]) for t in tables}
        )
        gate = asyncio.Semaphore(_CONCURRENCY)

        async def read(securable: Securable):
            async with gate:
                try:
                    return await self._grants.current(securable)
                except DatabricksError as e:
                    logger.warning("Reading grants on %s failed: %s", securable, e)
                    return _Failed(e)

        ordered = sorted(securables)
        results = await asyncio.gather(*(read(s) for s in ordered))
        return dict(zip(ordered, results, strict=True))

    async def _apply(
        self, changes: Changes, outcome: dict, summary: RunSummary
    ) -> None:
        per_securable: dict[Securable, tuple[dict, dict]] = defaultdict(
            lambda: (defaultdict(list), defaultdict(list))
        )
        for grant in changes.add:
            per_securable[grant.securable][0][grant.principal].append(grant.privilege)
        for grant in changes.remove:
            per_securable[grant.securable][1][grant.principal].append(grant.privilege)
        gate = asyncio.Semaphore(_CONCURRENCY)

        async def apply(securable: Securable, add: dict, remove: dict) -> None:
            async with gate:
                try:
                    await self._grants.apply(securable, dict(add), dict(remove))
                    summary.added += sum(len(v) for v in add.values())
                    summary.removed += sum(len(v) for v in remove.values())
                except UnknownPrincipal:
                    await self._apply_each(securable, add, remove, outcome, summary)
                except DatabricksError as e:
                    logger.warning("Changing grants on %s failed: %s", securable, e)
                    outcome[securable] = _Failed(e)
                    summary.errors += 1

        await asyncio.gather(
            *(apply(s, add, remove) for s, (add, remove) in per_securable.items())
        )

    async def _apply_each(
        self, securable: Securable, add: dict, remove: dict, outcome, summary
    ) -> None:
        """One principal at a time, to tell who Databricks does not know."""
        unknown = set()
        for principal in dict.fromkeys([*add, *remove]):
            one_add = {principal: add[principal]} if add.get(principal) else {}
            one_remove = {principal: remove[principal]} if remove.get(principal) else {}
            try:
                await self._grants.apply(securable, one_add, one_remove)
                summary.added += len(one_add.get(principal, []))
                summary.removed += len(one_remove.get(principal, []))
            except UnknownPrincipal:
                unknown.add(principal)
            except DatabricksError as e:
                logger.warning("Changing grants on %s failed: %s", securable, e)
                outcome[securable] = _Failed(e)
                summary.errors += 1
                return
        outcome[(securable, "unknown")] = unknown

    # --- what the pass found -------------------------------------------------------

    @staticmethod
    def _result(need: _Need, outcome: dict) -> tuple[str, str]:
        """What the pass found for one need: (result, detail). The table comes
        first: where there is none, a missing principal keeps no one from reading,
        and would show as a problem in every environment not in use yet."""
        table = Securable("table", need.table)
        if outcome.get(table) is None:
            return "waiting_for_table", ""
        if need.principal is None:
            return (
                "no_databricks_principal",
                f"{need.label} has no Databricks principal in {need.environment}",
            )
        both = (table, Securable("schema", schema_of(need.table)))
        for securable in both:
            if isinstance(outcome.get(securable), _Failed):
                return "error", outcome[securable].detail
        if any(need.principal in outcome.get((s, "unknown"), ()) for s in both):
            return (
                "no_databricks_principal",
                f"No Databricks account for {need.principal}",
            )
        return "applied", ""

    @classmethod
    def _states(cls, needs: list[_Need], outcome: dict) -> list[GrantState]:
        return [
            GrantState(
                need.product_id,
                need.port_name,
                need.environment,
                need.table,
                need.principal or need.label,
                *cls._result(need, outcome),
            )
            for need in needs
        ]

    @staticmethod
    def _unfinished(
        previous: Iterable[GrantState], rows: Iterable[GrantState], outcome: dict
    ) -> list[GrantState]:
        """The earlier rows of tables no longer opened to someone, where Unity
        Catalog answered with an error: kept, since without its row no pass would
        read the table again and the grant would stay."""
        current = {row[:5] for row in rows}
        kept = []
        for state in previous:
            table = Securable("table", state.securable)
            schema = Securable("schema", schema_of(state.securable))
            for result in (outcome.get(table), outcome.get(schema)):
                if isinstance(result, _Failed) and state[:5] not in current:
                    kept.append(
                        state._replace(
                            result="error", detail=result.detail, updated_at=None
                        )
                    )
                    break
        return kept

    @staticmethod
    def _unmanaged(
        changes: Changes, tables_of: dict[uuid.UUID, set[str]]
    ) -> dict[str, list[dict[str, Any]]]:
        """Per product, the grants on its tables, their schemas and catalogs that
        the platform did not make."""
        found: dict[str, list[dict[str, Any]]] = {}
        for product_id, tables in tables_of.items():
            names = (
                tables
                | {schema_of(t) for t in tables}
                | {t.split(".", 1)[0] for t in tables}
            )
            grants = sorted(
                g for g in changes.unmanaged if g.securable.full_name in names
            )
            if grants:
                found[str(product_id)] = [_as_dict(g) for g in grants]
        return found
