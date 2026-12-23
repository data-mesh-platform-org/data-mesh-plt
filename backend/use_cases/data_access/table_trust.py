"""Whether a port's table may be opened to those who read the port.

A contract's servers are free text, so naming a table proves nothing about whose
it is. In the gold schema of the product's domain, which its products share, the
contract tells: the port's must be the domain's. Bronze and silver are where a
domain works, and open to no one here; another domain's gold is that domain's to
open, through its own ports.

Any other schema opens when it is the one the product had to itself before domains
had theirs, or when an approved contract of its domain names the table. Never when
another domain's product had it.

Pure, no I/O.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from backend.domain.layers import GOLD, LAYERS, layer_schema
from backend.use_cases.data_access.reconcile_core import schema_of
from backend.use_cases.data_product.locations import TARGETS, own_schema, server

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping
    from typing import Any

    from backend.domain.entities.data_product import DataProduct, OutputPort
    from backend.domain.entities.domain import Domain, RemovedDomain

    # Each published (contract, version), with the domain its contract is in.
    Published = Mapping[tuple[uuid.UUID, str], uuid.UUID]

NO_REPOSITORY = "The product has no repository yet"
NOT_APPROVED = "The port's contract version is not approved, so it gives no access"
OTHER_DOMAINS_CONTRACT = (
    "The port's contract belongs to another domain, so it gives no access"
)
OTHER_DOMAINS_SCHEMA = (
    "The port's contract names another domain's schema, so it gives no access"
)
WORKING_LAYER = (
    "The port's contract names a bronze or silver schema, where only its domain"
    " works, so it gives no access"
)


def _same(name: str) -> str:
    """One spelling per name: Unity Catalog ignores case, and quotes or spaces
    around a part do not make it another schema."""
    return re.sub(r"[^\w.-]", "", name).casefold()


class TableTrust:
    def __init__(
        self,
        products: Iterable[DataProduct],
        published: Published,
        domains: Iterable[Domain | RemovedDomain],
    ) -> None:
        """`domains` includes the deleted ones whose schemas may still hold data."""
        self._published = published
        self._layers = {
            f"{target}.{layer_schema(layer, d.schema_name)}": (layer, d.id)
            for d in domains
            if d.schema_name
            for layer in LAYERS
            for target in TARGETS
        }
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
        schema = _same(schema_of(location))
        if schema in self._layers:
            return self._withheld_layer(product, port, *self._layers[schema])
        owner = self._owner.get(schema)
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

    @staticmethod
    def _withheld_layer(
        product: DataProduct, port: OutputPort, layer: str, domain_id: uuid.UUID
    ) -> str | None:
        if layer != GOLD:
            return WORKING_LAYER
        if domain_id != product.domain_id:
            return OTHER_DOMAINS_SCHEMA
        if not product.repo_url:
            return NO_REPOSITORY
        if port.contract is None or port.contract.domain_id != product.domain_id:
            return OTHER_DOMAINS_CONTRACT
        return None
