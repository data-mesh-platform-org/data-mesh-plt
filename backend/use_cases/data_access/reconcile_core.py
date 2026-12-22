"""What the reconciler changes in Unity Catalog: pure, no I/O.

Desired grants come from approved requests and own-domain members; actual grants
from Unity Catalog. Only `SELECT` on tables and `USE_SCHEMA` on schemas are the
platform's, and only for principals it manages (its users and its domains'
principals): it adds and removes nothing else, and reports the rest.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable

SecurableKind = Literal["schema", "table", "catalog"]

# The privilege the platform grants on each kind of securable.
_MANAGED_PRIVILEGE = {"table": "SELECT", "schema": "USE_SCHEMA"}
# Privileges that open a catalog or a schema, or add a schema, and touch no data
# already there.
_NO_DATA = frozenset({"USE_CATALOG", "USE_SCHEMA", "CREATE_SCHEMA", "BROWSE"})


class Securable(NamedTuple):
    kind: SecurableKind
    full_name: str


class Grant(NamedTuple):
    securable: Securable
    principal: str
    privilege: str


@dataclass(frozen=True)
class Changes:
    add: frozenset[Grant]
    remove: frozenset[Grant]
    # Grants the platform did not make: another principal's, or a privilege it
    # never grants, whoever holds it. Reported, never changed.
    unmanaged: frozenset[Grant]


def schema_of(table: str) -> str:
    """`catalog.schema` of a `catalog.schema.table`."""
    return table.rsplit(".", 1)[0]


def desired_grants(tables: Iterable[str], principals: Iterable[str]) -> set[Grant]:
    """`SELECT` on each table and `USE_SCHEMA` on its schema, for each principal."""
    tables, principals = list(tables), list(principals)
    grants = set()
    for table in tables:
        for principal in principals:
            grants.add(Grant(Securable("table", table), principal, "SELECT"))
            grants.add(
                Grant(Securable("schema", schema_of(table)), principal, "USE_SCHEMA")
            )
    return grants


def reaches_data(privilege: str) -> bool:
    """Whether `privilege` can read or change data, or let someone do it. One
    Databricks adds later counts, until it is known to be harmless."""
    return privilege not in _NO_DATA


def _platforms(grant: Grant) -> bool:
    return _MANAGED_PRIVILEGE.get(grant.securable.kind) == grant.privilege


def managed_grants(actual: Iterable[Grant], managed: set[str]) -> set[Grant]:
    """The actual grants the platform could have made."""
    return {g for g in actual if g.principal in managed and _platforms(g)}


def diff(desired: set[Grant], actual: set[Grant], managed: set[str]) -> Changes:
    """`USE_SCHEMA` stays while any desired table of that schema needs it, since
    `desired` holds it once for every table of the schema."""
    return Changes(
        add=frozenset(desired - actual),
        remove=frozenset(managed_grants(actual, managed) - desired),
        unmanaged=frozenset(actual - managed_grants(actual, managed)),
    )


def stop_reason(
    changes: Changes, managed_found: int, max_ratio: float, max_count: int
) -> str | None:
    """Why a full pass must not apply its changes: it would remove more than
    `max_count` grants, or more than `max_ratio` of the managed grants it found.
    A bug that empties the desired state looks exactly like that."""
    n = len(changes.remove)
    if n > max_count or n > max_ratio * managed_found:
        return f"Would remove {n} of {managed_found} managed grants"
    return None
