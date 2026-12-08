import logging
import uuid
from collections.abc import Awaitable
from typing import Any, List

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from backend.domain.entities.data_product import (
    PRODUCT_SECTIONS,
    ContractRef,
    DataProduct,
    DataProductRuleError,
    InputPort,
    ManagementPort,
    OutputPort,
    empty_product_description,
)
from backend.domain.entities.user import User
from backend.domain.interfaces.data_contract_repository import IDataContractRepository
from backend.domain.interfaces.domain_repository import IDomainRepository
from backend.infra.github_client import GitHubClient
from backend.interface.dependencies import (
    get_create_data_product_use_case,
    get_data_contract_repository,
    get_delete_data_product_use_case,
    get_domain_repository,
    get_get_data_product_use_case,
    get_github_client,
    get_list_contract_ports_use_case,
    get_list_data_products_use_case,
    get_update_data_product_use_case,
)
from backend.interface.routers.product_repository import (
    refresh_platform_files,
    repo_full_name,
)
from backend.interface.schemas.data_product import (
    DataProductResponseModel,
    DataProductWriteModel,
    InputPortModel,
    ManagementPortModel,
    OutputPortModel,
    PortUsageResponseModel,
)
from backend.interface.security import get_current_user
from backend.use_cases.data_product.contract_ports import ListContractPortsUseCase
from backend.use_cases.data_product.delete import DeleteDataProductUseCase
from backend.use_cases.data_product.get import GetDataProductUseCase
from backend.use_cases.data_product.list import ListDataProductsUseCase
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


@router.post("/data-products", response_model=DataProductResponseModel, status_code=201)
async def create_data_product(
    body: DataProductWriteModel,
    use_case: CreateDataProductUseCase = Depends(get_create_data_product_use_case),
    _: User = Depends(get_current_user),
):
    """Creates the product only: its repository is created from the product page
    (POST /data-products/{id}/repository), with the language chosen there."""
    saved = await _saving(use_case.execute(**_fields(body)))
    return _to_response(saved.product, saved.warnings)


@router.get("/data-products", response_model=List[DataProductResponseModel])
async def list_data_products(
    use_case: ListDataProductsUseCase = Depends(get_list_data_products_use_case),
    _: User = Depends(get_current_user),
):
    products = await use_case.execute()
    return [_to_response(p) for p in products]


@router.get("/data-products/{product_id}", response_model=DataProductResponseModel)
async def get_data_product(
    product_id: uuid.UUID,
    use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    _: User = Depends(get_current_user),
):
    product = await use_case.execute(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Data product not found")
    return _to_response(product)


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
    _: User = Depends(get_current_user),
):
    saved = await _saving(use_case.execute(product_id, **_fields(body)))
    if saved is None:
        raise HTTPException(status_code=404, detail="Data product not found")
    await refresh_platform_files(github, contracts, domains, saved.product)
    return _to_response(saved.product, saved.warnings)


@router.delete("/data-products/{product_id}", status_code=204)
async def delete_data_product(
    product_id: uuid.UUID,
    use_case: DeleteDataProductUseCase = Depends(get_delete_data_product_use_case),
    get_use_case: GetDataProductUseCase = Depends(get_get_data_product_use_case),
    github: GitHubClient | None = Depends(get_github_client),
    _: User = Depends(get_current_user),
):
    product = await get_use_case.execute(product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Data product not found")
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
