"""Whether a port's table may be opened to those who read the port.

A contract's servers are free text, so naming a table proves nothing about whose
it is. A port opens a table only when the table is in the product's own schema,
the one its repository writes to, or when an approved contract of the product's
domain names the table. Never when the schema is the own one of another domain's
product: that domain decides who reads it, through its own ports.

Pure, no I/O.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from backend.use_cases.data_access.reconcile_core import schema_of
from backend.use_cases.data_product.locations import TARGETS, own_schema, server

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping
    from typing import Any

    from backend.domain.entities.data_product import DataProduct, OutputPort

    # Each published (contract, version), with the domain its contract is in.
    Published = Mapping[tuple[uuid.UUID, str], uuid.UUID]

NO_REPOSITORY = "The product has no repository yet"
NOT_APPROVED = "The port's contract version is not approved, so it gives no access"
OTHER_DOMAINS_CONTRACT = (
    "The port's contract belongs to another domain, so it gives no access"
)
OTHER_DOMAINS_SCHEMA = (
    "The port's contract names the schema of another domain's product,"
    " so it gives no access"
)


def _same(name: str) -> str:
    """One spelling per name: Unity Catalog ignores case, and quotes or spaces
    around a part do not make it another schema."""
    return re.sub(r"[^\w.-]", "", name).casefold()


class TableTrust:
    def __init__(self, products: Iterable[DataProduct], published: Published) -> None:
        self._published = published
        self._owner = {
            f"{target}.{own_schema(p)}": p
            for p in products
            if p.repo_url
            for target in TARGETS
        }

    def withheld(
        self,
        product: DataProduct,
        port: OutputPort,
        contract: dict[str, Any],
        target: str,
        location: str,
    ) -> str | None:
        """Why `location` gives no access, or None when it does. `contract` is the
        port's, at its pinned version."""
        owner = self._owner.get(_same(schema_of(location)))
        if owner is not None and owner.id == product.id:
            return None
        if server(contract, target) is None:
            return NO_REPOSITORY
        if owner is not None and owner.domain_id != product.domain_id:
            return OTHER_DOMAINS_SCHEMA
        ref = (port.contract_id, port.version or "")
        if ref not in self._published:
            return NOT_APPROVED
        if self._published[ref] != product.domain_id:
            return OTHER_DOMAINS_CONTRACT
        return None
