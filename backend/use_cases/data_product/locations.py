"""Where each port's tables live in Unity Catalog, per target.

Pure, no I/O. Each port's tables and columns come from its contract's ODCS
`schema`, at the port's pinned version, and each table's location per target from
the contract's Databricks `servers`. Where a contract says nothing, its table is
in the gold schema of the domain whose product writes it: this product's for an
output, the producing one's for an input. An output without a contract is a working
table, in silver.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from backend.domain.layers import GOLD, SILVER, layer_schema
from backend.domain.naming import slugify, snake

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping

    from backend.domain.entities.data_product import (
        DataProduct,
        InputPort,
        OutputPort,
    )

    Snapshots = Mapping[tuple[uuid.UUID, str], dict[str, Any]]

TARGETS = ("dev", "pre", "pro")
# The server type of the platform where products write and access is granted.
DATABRICKS = "databricks"


class TableLocation(NamedTuple):
    port: str
    # A unique identifier for the table in code: `<port>__<table>`.
    key: str
    name: str
    columns: list[dict]
    # Target to `catalog.schema.table`; empty when nothing says where.
    locations: dict[str, str]


def repo_name(product: DataProduct) -> str:
    """The name the platform gives a product's repository."""
    return f"dp-{slugify(product.domain)}-{slugify(product.name)}"


def existing_repo(product: DataProduct) -> str | None:
    """The name of the product's repository, once it has one."""
    return product.repo_url.rstrip("/").rsplit("/", 1)[-1] if product.repo_url else None


def own_schema(product: DataProduct) -> str:
    """The schema a product had to itself before domains had theirs. GitHub keeps a
    repository's name unique, so once there is one no other product has it."""
    name = existing_repo(product) or repo_name(product)
    return snake(name.removeprefix("dp-"))


def server(snapshot: dict[str, Any], target: str) -> dict[str, Any] | None:
    """The contract's Databricks server for `target`, when it names a schema."""
    return next(
        (
            s
            for s in snapshot.get("servers") or []
            if s.get("type") == DATABRICKS
            and s.get("environment") == target
            and s.get("catalog")
            and s.get("schema")
        ),
        None,
    )


def declared_platforms(contract: dict[str, Any]) -> list[str]:
    """The types of the contract's servers, once each: where it says its data is."""
    types = (s.get("type") for s in contract.get("servers") or [])
    return list(dict.fromkeys(t for t in types if t))


def only_elsewhere(platforms: list[str]) -> bool:
    """Whether the data is known to be outside Databricks, the only platform where
    access is granted."""
    return bool(platforms) and DATABRICKS not in platforms


def snapshot(port: InputPort | OutputPort, snapshots: Snapshots) -> dict[str, Any]:
    """The ODCS document of the port's contract at its pinned version."""
    if port.contract_id is None:
        return {}
    return snapshots.get((port.contract_id, port.version or ""), {})


def _column(prop: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": prop["name"],
        "logical_type": prop.get("logicalType") or "",
        "required": bool(prop.get("required", False)),
    }


def _tables(contract: dict[str, Any], port: str) -> list[tuple[str, list[dict]]]:
    """(name, columns) of each ODCS schema object; a port-named table without
    columns when the contract has none (or the port has no contract)."""
    objects = [o for o in contract.get("schema") or [] if o.get("name")]
    if not objects:
        return [(snake(port), [])]
    return [
        (o["name"], [_column(p) for p in o.get("properties") or [] if p.get("name")])
        for o in objects
    ]


class _Keys:
    """Unique identifiers for tables in code: `<port>__<table>`."""

    def __init__(self, seen: set[str] | None = None) -> None:
        self._seen: set[str] = set(seen or ())

    def __call__(self, port: str, table: str) -> str:
        base = f"{snake(port)}__{snake(table)}"
        if not base.isidentifier():
            base = f"t_{base}"
        key, n = base, 1
        while key in self._seen:
            n += 1
            key = f"{base}_{n}"
        self._seen.add(key)
        return key


def _port_tables(
    port: str,
    contract: dict[str, Any],
    fallback: str | None,
    keys: _Keys,
    taken: set[str] | None = None,
) -> list[TableLocation]:
    """The port's tables, each with its location per target: the contract's
    server for the target, else `<target>.<fallback>.<table>`, else unknown.

    With `taken` (the product's outputs so far), a table that would land where
    another output already writes is renamed `<port>_<table>`, so no output
    overwrites another."""

    def locations(table: str) -> dict[str, str]:
        found = {}
        for target in TARGETS:
            declared = server(contract, target)
            if declared:
                found[target] = f"{declared['catalog']}.{declared['schema']}.{table}"
            else:
                found[target] = f"{target}.{fallback}.{table}" if fallback else ""
        return found

    tables = []
    for name, columns in _tables(contract, port):
        where = locations(name)
        if taken is not None and taken & {loc for loc in where.values() if loc}:
            name = f"{snake(port)}_{name}"
            where = locations(name)
        if taken is not None:
            taken.update(loc for loc in where.values() if loc)
        tables.append(TableLocation(port, keys(port, name), name, columns, where))
    return tables


def output_tables(
    product: DataProduct, snapshots: Snapshots
) -> dict[str, list[TableLocation]]:
    """Port name to the tables each output writes."""
    keys, taken = _Keys(), set[str]()

    def schema(port: OutputPort) -> str:
        layer = SILVER if port.contract_id is None else GOLD
        return layer_schema(layer, product.domain_schema)

    return {
        p.name: _port_tables(p.name, snapshot(p, snapshots), schema(p), keys, taken)
        for p in product.output_ports
    }


def written_by_another(
    product: DataProduct, others: Iterable[DataProduct], snapshots: Snapshots
) -> tuple[str, str] | None:
    """The first table of `product`'s outputs that one of `others` writes too, and
    that product's name."""

    def written(p: DataProduct) -> list[str]:
        tables = [t for port in output_tables(p, snapshots).values() for t in port]
        return [loc for t in tables for loc in t.locations.values() if loc]

    # Unity Catalog ignores case.
    taken = {loc.casefold(): other.name for other in others for loc in written(other)}
    for loc in written(product):
        if loc.casefold() in taken:
            return loc, taken[loc.casefold()]
    return None


def input_tables(
    product: DataProduct,
    snapshots: Snapshots,
    outputs: Mapping[str, list[TableLocation]] | None = None,
) -> dict[str, list[TableLocation]]:
    """Port name to the tables each input reads; none for an input without a
    contract. `outputs` (from output_tables) keeps keys unique across both."""
    keys = _Keys({t.key for tables in (outputs or {}).values() for t in tables})
    found: dict[str, list[TableLocation]] = {}
    for port in product.input_ports:
        if port.contract_id is None:
            found[port.name] = []
            continue
        producer = next((r for r in port.produced_by if r.domain_schema), None)
        fallback = layer_schema(GOLD, producer.domain_schema) if producer else None
        found[port.name] = _port_tables(
            port.name, snapshot(port, snapshots), fallback, keys
        )
    return found
