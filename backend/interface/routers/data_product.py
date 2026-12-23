import logging
import uuid
from collections import defaultdict
from collections.abc import Awaitable
from typing import Any, List

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from backend.domain.domain_access import can_delete_products
from backend.domain.entities.data_product import (
    PRODUCT_SECTIONS,
    ContractRef,
    DataProduct,
    DataProductRuleError,
    InputPort,
    ManagementPort,
    OutputPort,
    PortUsage,
    empty_product_description,
)
from backend.domain.entities.user import User
from backend.domain.interfaces.access_request_repository import (
    IAccessRequestRepository,
)
from backend.domain.interfaces.data_contract_repository import IDataContractRepository
from backend.domain.interfaces.data_product_repository import IDataProductRepository
from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.infra.github_client import GitHubClient
from backend.infra.postgres import get_db_connection
from backend.interface.access_hooks import (
    after_product_update,
    end_access_to_product,
)
from backend.interface.dependencies import (
    get_access_request_repository,
    get_create_data_product_use_case,
    get_data_contract_repository,
    get_data_product_repository,
    get_delete_data_product_use_case,
    get_domain_repository,
    get_get_data_product_use_case,
    get_github_client,
    get_list_contract_ports_use_case,
    get_list_data_products_use_case,
    get_reconcile_access,
    get_update_data_product_use_case,
)
from backend.interface.permissions import (
    ensure_may_change_product,
    member_domain_ids,
)
from backend.interface.routers.product_repository import (
    refresh_platform_files,
    repo_full_name,
)
from backend.interface.schemas.data_product import (
    AccessTargetModel,
    DataProductResponseModel,
    DataProductWriteModel,
    InputPortModel,
    ManagementPortModel,
    OutputPortModel,
    PortUsageResponseModel,
)
from backend.interface.security import get_current_user
from backend.use_cases.data_access.port_snapshots import Snapshots, port_snapshots
from backend.use_cases.data_access.reconcile import ReconcileAccess
from backend.use_cases.data_product.contract_ports import ListContractPortsUseCase
from backend.use_cases.data_product.delete import DeleteDataProductUseCase
from backend.use_cases.data_product.get import GetDataProductUseCase
from backend.use_cases.data_product.list import ListDataProductsUseCase
from backend.use_cases.data_product.locations import (
    DATABRICKS,
    declared_platforms,
    only_elsewhere,
    snapshot,
)
from backend.use_cases.data_product.odps import odps_yaml
from backend.use_cases.data_product.save import (
    CreateDataProductUseCase,
    SavedProduct,
    UpdateDataProductUseCase,
)

logger = logging.getLogger(__name__)

router = APIRouter()


async def _archive_product_repo(
    github: GitHubClient | None, product: DataProduct
) -> None:
    if github is None or not product.repo_url:
        return
    try:
        await github.archive_repo(repo_full_name(product.repo_url))
    except Exception as exc:
        logger.warning(
            "GitHub archive failed for product %s: %s",
            product.id,
            exc,
            exc_info=True,
        )


def _compact(value: Any) -> Any:
    """A section as stored: what the request set, without unset or empty fields,
    as ODPS omits them. Plain values pass through."""
    if isinstance(value, BaseModel):
        return value.model_dump(exclude_defaults=True)
    if isinstance(value, list):
        return [_compact(item) for item in value]
    return value


def _rows(items: list[BaseModel]) -> tuple[dict[str, Any], ...]:
    return tuple(_compact(items))


def _input_port(port: InputPortModel) -> InputPort:
    return InputPort(
        name=port.name,
        contract_id=port.contract_id,
        version=port.version,
        deprecated=port.deprecated,
        authoritative_definitions=_rows(port.authoritative_definitions),
        tags=tuple(port.tags),
        custom_properties=_rows(port.custom_properties),
    )


def _output_port(port: OutputPortModel) -> OutputPort:
    return OutputPort(
        name=port.name,
        contract_id=port.contract_id,
        version=port.version,
        type=port.type,
        description=port.description,
        deprecated=port.deprecated,
        authoritative_definitions=_rows(port.authoritative_definitions),
        input_contracts=tuple(
            ContractRef(r.contract_id, r.version) for r in port.input_contracts
        ),
        tags=tuple(port.tags),
        custom_properties=_rows(port.custom_properties),
        synonyms=_rows(port.synonyms),
        context=_compact(port.context),
        sbom=_rows(port.sbom),
    )


def _management_port(port: ManagementPortModel) -> ManagementPort:
    return ManagementPort(
        name=port.name,
        content=port.content,
        type=port.type,
        url=port.url,
        channel=port.channel,
        description=port.description,
        deprecated=port.deprecated,
        tags=tuple(port.tags),
        custom_properties=_rows(port.custom_properties),
        authoritative_definitions=_rows(port.authoritative_definitions),
    )


def _fields(body: DataProductWriteModel) -> dict[str, Any]:
    return {
        "name": body.name,
        # The three texts always; the lists only when set.
        "description": {**empty_product_description(), **_compact(body.description)},
        "domain_id": body.domain_id,
        "status": body.status,
        **{section: _compact(getattr(body, section)) for section in PRODUCT_SECTIONS},
        "input_ports": [_input_port(p) for p in body.input_ports],
        "output_ports": [_output_port(p) for p in body.output_ports],
        "management_ports": [_management_port(m) for m in body.management_ports],
    }


async def _saving(pending: Awaitable[SavedProduct | None]) -> SavedProduct | None:
    """Broken product rules are a 422 with one message per rule."""
    try:
        return await pending
    except DataProductRuleError as e:
        raise HTTPException(
            status_code=422, detail=[{"msg": m} for m in e.messages]
        ) from None


def _to_response(
    product: DataProduct, warnings: list[str] | None = None
) -> DataProductResponseModel:
    response = DataProductResponseModel.model_validate(product)
    return response.model_copy(update={"warnings": warnings or []})


def _platforms(port: InputPort | OutputPort, snapshots: Snapshots | None) -> list[str]:
    """Where the port's data is: what its contract declares, else Databricks, where
    the platform places the tables its products write. Empty when neither says, or
    without `snapshots`."""
    if port.contract_id is None or snapshots is None:
        return []
    declared = declared_platforms(snapshot(port, snapshots))
    written = isinstance(port, OutputPort) or bool(port.produced_by)
    return declared or ([DATABRICKS] if written else [])


def _output_access(
    product: DataProduct,
    port: OutputPort,
    member_of: set[uuid.UUID],
    summary: dict[tuple[uuid.UUID, str], str],
    platforms: list[str],
    requestable: bool,
) -> str:
    if port.contract_id is None or only_elsewhere(platforms):
        return "not_requestable"
    if product.domain_id in member_of:
        return "own_domain"
    offered = "none" if requestable else "not_requestable"
    return summary.get((product.id, port.name), offered)


def _input_access(
    product: DataProduct,
    port: InputPort,
    producers: dict[tuple[uuid.UUID, str], list[PortUsage]],
    read: dict[tuple[uuid.UUID, uuid.UUID, str], str],
    platforms: list[str],
    requestable: bool,
) -> tuple[str, dict | None]:
    """The consuming product's domain's access to the output port that produces
    the input's contract version, and that port."""
    if port.contract_id is None or only_elsewhere(platforms):
        return "not_requestable", None
    found = producers.get((port.contract_id, port.version), [])
    if not found:
        return "none", None
    if any(u.domain == product.domain for u in found):
        return "own_domain", None
    statuses = {read.get((product.domain_id, u.product_id, u.port_name)) for u in found}
    access = next((s for s in ("approved", "pending") if s in statuses), "none")
    if access == "none" and not requestable:
        return "not_requestable", None
    target = found[0]
    return access, {"product_id": target.product_id, "port_name": target.port_name}


async def _with_access(
    products: list[DataProduct],
    user: User,
    db,
    requests: IAccessRequestRepository,
    product_repo: IDataProductRepository,
    contracts: IDataContractRepository,
    snapshots: Snapshots | None = None,
) -> list[DataProductResponseModel]:
    """Each port's access, whatever the number of products: the caller's
    memberships, the producers of the inputs' contracts, the caller's requests,
    the consuming domains' requests and the ports' published contracts are one
    query each. With the ports' contracts in `snapshots`, also where each port's
    data is."""
    member_of = await member_domain_ids(user.id, db)
    contract_ids = {
        port.contract_id
        for p in products
        for port in p.input_ports
        if port.contract_id is not None and port.version
    }
    producers: dict[tuple[uuid.UUID, str], list[PortUsage]] = defaultdict(list)
    if contract_ids:
        for usage in await product_repo.list_port_usage(list(contract_ids)):
            if usage.role == "output":
                producers[(usage.contract_id, usage.version)].append(usage)
    summary = await requests.access_summary(
        user.id, list(member_of), [p.id for p in products]
    )
    producer_ids = list(
        dict.fromkeys(u.product_id for found in producers.values() for u in found)
    )
    consuming = list(dict.fromkeys(p.domain_id for p in products if p.input_ports))
    read = await requests.domain_access(consuming, producer_ids) if producer_ids else {}
    pinned = {
        (port.contract_id, port.version)
        for p in products
        for port in [*p.input_ports, *p.output_ports]
        if port.contract_id is not None and port.version
    }
    # Only an approved contract offers a request.
    published = await contracts.published_versions(list(pinned))
    responses = []
    for product in products:
        response = _to_response(product)
        outputs = [
            model.model_copy(
                update={
                    "platforms": (platforms := _platforms(port, snapshots)),
                    "access": _output_access(
                        product,
                        port,
                        member_of,
                        summary,
                        platforms,
                        (port.contract_id, port.version) in published,
                    ),
                }
            )
            for port, model in zip(product.output_ports, response.output_ports)
        ]
        inputs = []
        for port, model in zip(product.input_ports, response.input_ports):
            platforms = _platforms(port, snapshots)
            access, target = _input_access(
                product,
                port,
                producers,
                read,
                platforms,
                (port.contract_id, port.version) in published,
            )
            inputs.append(
                model.model_copy(
                    update={
                        "platforms": platforms,
                        "access": access,
                        "access_target": AccessTargetModel(**target)
                        if target
                        else None,
                    }
                )
            )
        responses.append(
            response.model_copy(update={"output_ports": outputs, "input_ports": inputs})
        )
    return responses


@router.post("/data-products", response_model=DataProductResponseModel, status_code=201)
async def create_data_product(
    body: DataProductWriteModel,
    use_case: CreateDataProductUseCase = Depends(get_create_data_product_use_case),
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    """Creates the product only: its repository is created from the product page
    (POST /data-products/{id}/repository), with the language chosen there."""
    await ensure_may_change_product(user, db, {body.domain_id})
    saved = await _saving(use_case.execute(**_fields(body)))
    return _to_response(saved.product, saved.warnings)


@router.get("/data-products", response_model=List[DataProductResponseModel])
async def list_data_products(
    use_case: ListDataProductsUseCase = Depends(get_list_data_products_use_case),
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    requests: IAccessRequestRepository = Depends(get_access_request_repository),
    product_repo: IDataProductRepository = Depends(get_data_product_repository),
    contracts: IDataContractRepository = Depends(get_data_contract_repository),
):
    products = await use_case.execute()
    return await _with_access(products, user, db, requests, product_repo, contracts)


@router.get("/data-products/{product_id}", response_model=DataProductResponseModel)
async def get_data_product(
    product_id: uuid.UUID,
    use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
    requests: IAccessRequestRepository = Depends(get_access_request_repository),
    product_repo: IDataProductRepository = Depends(get_data_product_repository),
    contracts: IDataContractRepository = Depends(get_data_contract_repository),
):
    product = await use_case.execute(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Data product not found")
    snapshots = await port_snapshots(
        [*product.input_ports, *product.output_ports], contracts
    )
    (response,) = await _with_access(
        [product], user, db, requests, product_repo, contracts, snapshots
    )
    return response


@router.get("/data-products/{product_id}/odps", response_class=PlainTextResponse)
async def get_data_product_odps(
    product_id: uuid.UUID,
    use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    _: User = Depends(get_current_user),
):
    """The product as an ODPS v1.1.0 document, in YAML."""
    product = await use_case.execute(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Data product not found")
    return PlainTextResponse(odps_yaml(product), media_type="text/plain")


@router.put("/data-products/{product_id}", response_model=DataProductResponseModel)
async def update_data_product(
    product_id: uuid.UUID,
    body: DataProductWriteModel,
    use_case: UpdateDataProductUseCase = Depends(get_update_data_product_use_case),
    contracts: IDataContractRepository = Depends(get_data_contract_repository),
    domains: IDomainRepository = Depends(get_domain_repository),
    github: GitHubClient | None = Depends(get_github_client),
    get_use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    requests: IAccessRequestRepository = Depends(get_access_request_repository),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    before = await get_use_case.execute(product_id)
    touched = {body.domain_id} | ({before.domain_id} if before else set())
    await ensure_may_change_product(user, db, touched)
    saved = await _saving(use_case.execute(product_id, **_fields(body)))
    if saved is None:
        raise HTTPException(status_code=404, detail="Data product not found")
    if before is not None:
        await after_product_update(before, saved.product, requests, reconcile)
    await refresh_platform_files(github, contracts, domains, saved.product)
    return _to_response(saved.product, saved.warnings)


@router.delete("/data-products/{product_id}", status_code=204)
async def delete_data_product(
    product_id: uuid.UUID,
    use_case: DeleteDataProductUseCase = Depends(get_delete_data_product_use_case),
    get_use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    github: GitHubClient | None = Depends(get_github_client),
    requests: IAccessRequestRepository = Depends(get_access_request_repository),
    reconcile: ReconcileAccess = Depends(get_reconcile_access),
    user: User = Depends(get_current_user),
    db=Depends(get_db_connection),
):
    product = await get_use_case.execute(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Data product not found")
    await ensure_may_change_product(user, db, {product.domain_id}, can_delete_products)
    await end_access_to_product(product, requests, reconcile)
    deleted = await use_case.execute(product_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Data product not found")
    await _archive_product_repo(github, product)


@router.get(
    "/data-contracts/{contract_id}/ports",
    response_model=list[PortUsageResponseModel],
)
async def list_contract_ports(
    contract_id: uuid.UUID,
    use_case: ListContractPortsUseCase = Depends(get_list_contract_ports_use_case),
    _: User = Depends(get_current_user),
):
    """Who produces and who consumes this contract: every port that references it."""
    usage = await use_case.execute(contract_id)
    if usage is None:
        raise HTTPException(status_code=404, detail="Data contract not found")
    return [PortUsageResponseModel.model_validate(u) for u in usage]
