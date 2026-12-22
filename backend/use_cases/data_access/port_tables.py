"""The Unity Catalog tables each output port gives access to.

One source for both sides: what the reconciler grants on, and what a person is
shown before they ask, so the two cannot differ.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import yaml

from backend.use_cases.data_product.locations import output_tables

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable

    from backend.domain.entities.data_product import (
        DataProduct,
        InputPort,
        OutputPort,
    )
    from backend.domain.interfaces.data_contract_repository import (
        IDataContractRepository,
    )
    from backend.use_cases.data_product.locations import TableLocation

Snapshots = dict[tuple["uuid.UUID", str], dict[str, Any]]


async def port_snapshots(
    ports: Iterable[InputPort | OutputPort], contracts: IDataContractRepository
) -> Snapshots:
    """The ODCS document of every port's contract at its pinned version, in one
    query."""
    refs = list(
        dict.fromkeys(
            (port.contract_id, port.version)
            for port in ports
            if port.contract_id is not None and port.version
        )
    )
    yamls = await contracts.get_version_yamls(refs)
    return {ref: yaml.safe_load(text) or {} for ref, text in yamls.items()}


async def output_snapshots(
    products: Iterable[DataProduct], contracts: IDataContractRepository
) -> Snapshots:
    return await port_snapshots(
        (p for d in products for p in d.output_ports), contracts
    )


def port_tables(
    product: DataProduct, snapshots: Snapshots
) -> dict[str, list[TableLocation]]:
    """Port name to its tables. The product's repository names its convention
    schema."""
    repo = product.repo_url.rstrip("/").rsplit("/", 1)[-1] if product.repo_url else None
    return output_tables(product, snapshots, repo)
